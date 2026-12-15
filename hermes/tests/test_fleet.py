"""The workforce (fleet.py): roster, mint and retire guards, archives and restore, model pinning and the chief's tools."""

import contextlib
import importlib
import importlib.util
import json
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "hermes/plugins/chief-dashboard-bridge"
RUNTIME = ROOT / "hermes/tests/.runtime"
package = types.ModuleType("test_fleet_plugin")
package.__path__ = [str(PLUGIN)]
sys.modules.setdefault(package.__name__, package)
if "hermes_constants" not in sys.modules:
    constants = types.ModuleType("hermes_constants")
    constants.get_default_hermes_root = lambda: str(RUNTIME / "hermes")
    constants.named_profile_is_deleted = lambda _: False
    sys.modules["hermes_constants"] = constants
data = importlib.import_module("test_fleet_plugin.data")
persona = importlib.import_module("test_fleet_plugin.persona")
providers = importlib.import_module("test_fleet_plugin.providers")
second_brain = importlib.import_module("test_fleet_plugin.second_brain")
fleet = importlib.import_module("test_fleet_plugin.fleet")
role_packs = importlib.import_module("test_fleet_plugin.role_packs")
REAL_BUSY = fleet._busy

_MISSING = object()
SOUL = (
    "You are Nova, the planner. You keep the week on track.\n\n"
    "## Job\nPlan the week. Load skill `researcher-runbook` for every card.\n\n"
    "## Hard constraints\nAsk before anything that sends.\n\n"
    "## Reporting and hand-off\nStatus, paths, checks, open questions.\n\n"
    "## What you are not\nNot a writer.\n\n"
    "## When you disagree\nSay so once, with the reason."
)
BRIEF = {
    "role_type": "researcher",
    "use_for": "questions that need sources",
    "not_for": "drafting posts",
    "acceptance": ["every claim has a source", "the answer fits one screen"],
    "first_task": "Find three sources on the week's main question.",
}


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


def write_yaml(path: Path, value: dict) -> None:
    path.write_text(yaml.safe_dump(value), encoding="utf-8")


class FleetTestCase(unittest.TestCase):
    def setUp(self):
        RUNTIME.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.profiles = self.root / "profiles"
        self.chief = self.profiles / "chief"
        self.chief.mkdir(parents=True)
        write_yaml(self.chief / "config.yaml", {"model": {"provider": "nova", "default": "nova-small"}})
        self.ada = self.profiles / "ada"
        self.ada.mkdir()
        write_yaml(self.ada / "profile.yaml", {"description": "Finds sources", "ui_meta": {"hermes-bots": {"title": "Ada - Research"}}})
        write_yaml(self.ada / "config.yaml", {"model": {"provider": "nova", "default": "nova-small"}, "terminal": {"cwd": "D:/work/ada"}})
        for name in (".hidden", "default", "gone"):
            (self.profiles / name).mkdir()
        self.busy: set[str] = set()
        for target, name, value in (
            (data, "install_root", lambda: self.root),
            (data, "named_profile_is_deleted", lambda path: Path(path).name == "gone"),
            (data, "chief_config_scope", contextlib.nullcontext),
            (persona, "profile_scope", lambda home: contextlib.nullcontext()),
            (fleet, "_busy", lambda name, jobs=None: name in self.busy),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.hermes_calls: list[tuple] = []

    def sections(self) -> dict:
        return json.loads((self.root / "bot-sections.json").read_text(encoding="utf-8"))


class RosterTests(FleetTestCase):
    def test_only_real_workers_are_listed(self):
        result = fleet.roster()
        self.assertEqual(result["contract"], fleet.CONTRACT)
        self.assertEqual(
            result["workers"],
            [
                {
                    "id": "ada",
                    "title": "Ada - Research",
                    "description": "Finds sources",
                    "model": {"provider": "nova", "model": "nova-small"},
                    "cwd": "D:/work/ada",
                    "working": False,
                }
            ],
        )
        self.assertEqual(result["archives"], [])

    def test_the_board_is_read_once_for_the_whole_roster(self):
        for name in ("vega", "orion"):
            (self.profiles / name).mkdir()
        reads = []
        board = {"jobs": {"vega": {"status": "working"}}}
        with (
            patch.object(fleet, "_busy", REAL_BUSY),
            patch.object(data, "work_status", lambda: reads.append(1) or board),
            patch.object(data, "job_for_person", lambda jobs, name: jobs.get(name) or {}),
        ):
            workers = {w["id"]: w["working"] for w in fleet.roster()["workers"]}
        self.assertEqual(workers, {"ada": False, "orion": False, "vega": True})
        self.assertEqual(len(reads), 1)

    def test_a_bare_profile_is_described_by_its_folder(self):
        bare = self.profiles / "vega"
        bare.mkdir()
        self.busy.add("vega")
        worker = next(w for w in fleet.roster()["workers"] if w["id"] == "vega")
        self.assertEqual(worker, {"id": "vega", "title": "vega", "description": "", "model": {"provider": "", "model": ""}, "cwd": "", "working": True})


class MintTests(FleetTestCase):
    def setUp(self):
        super().setUp()

        def create_profile(name, no_alias, no_skills, description):
            self.hermes_calls.append(("create", name, no_alias, no_skills, description))
            home = self.profiles / name
            home.mkdir()
            write_yaml(home / "config.yaml", {"display": {"compact": True}})
            write_yaml(home / "profile.yaml", {"ui_meta": "not a mapping"})
            return str(home)

        self.saved_config: list[tuple] = []
        fake_module(self, "hermes_cli")
        fake_module(self, "hermes_cli.profiles", create_profile=create_profile)
        fake_module(
            self,
            "hermes_cli.profile_model_seed",
            launch_model_seed=lambda raw: {"model": dict(raw["model"])},
            merge_endpoint_seed=lambda dst, seed: {**dst, **{k: v for k, v in seed.items() if k != "model"}},
        )
        fake_module(self, "hermes_cli.config", read_user_config_raw=lambda path: yaml.safe_load(Path(path).read_text(encoding="utf-8")))
        fake_module(self, "cli", save_config_value=lambda key, value: self.saved_config.append((key, value)) or True)

        def setup(home, plan):
            self.hermes_calls.append(("setup", Path(home).name, plan["role"]["type"], plan["vault"], plan.get("routine")))
            return {
                "vault": plan["vault"],
                "skills": list(plan["role"]["skills"]),
                "pinned": list(plan["role"]["pin"]),
                "toolsOff": list(plan["role"]["toolsOff"]),
                "reportTo": "chief",
                "written": {"files": ["skills/helper-role/x/SKILL.md"], "config": {"agent.disabled_toolsets": plan["role"]["toolsOff"]}},
            }

        def card(record, workdir, skills):
            self.hermes_calls.append(("card", record["id"], tuple(skills), tuple(record["acceptance"])))
            return "t_first"

        for target, name, value in (
            (providers, "grant_provider", lambda slug, home: self.hermes_calls.append(("grant", slug, Path(home).name)) or {"ok": True, "keys": 1}),
            (second_brain, "shared_skill_names", lambda level, **kw: ["second-brain"] if level in ("read", "write") else []),
            (role_packs, "setup", setup),
            (role_packs, "create_first_card", card),
            (role_packs, "archive_card", lambda task: self.hermes_calls.append(("archive card", task))),
            (role_packs, "first_card_state", lambda task: "pending"),
            (fleet, "_arm_helper_results", lambda: self.hermes_calls.append(("arm helper results",))),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def mint(self, **overrides):
        args = {"name": "nova", "display_name": "Nova", "role": "Planner", "description": "Plans the week.", "soul": SOUL, "owner_signed": True, **BRIEF}
        args.update(overrides)
        return fleet.mint(
            args["name"],
            args["display_name"],
            args["role"],
            args["description"],
            args["soul"],
            owner_signed=args["owner_signed"],
            cwd=args.get("cwd", ""),
            look=args.get("look"),
            role_type=args["role_type"],
            use_for=args["use_for"],
            not_for=args["not_for"],
            acceptance=args["acceptance"],
            first_task=args["first_task"],
            vault=args.get("vault"),
            routine=args.get("routine"),
            provider=args.get("provider", ""),
            model=args.get("model", ""),
            reasoning_effort=args.get("reasoning_effort", ""),
            turn_budget=args.get("turn_budget"),
        )

    def test_mint_needs_sign_off_and_valid_parts(self):
        cases = [
            ({"owner_signed": False}, "sign-off"),
            ({"name": "n"}, "lowercase id"),
            ({"name": "1nova"}, "lowercase id"),
            ({"name": "nova desk"}, "lowercase id"),
            ({"name": "../nova"}, "lowercase id"),
            ({"name": "n" * 33}, "lowercase id"),
            ({"name": "chief"}, "lowercase id"),
            ({"name": "default"}, "lowercase id"),
            ({"display_name": "  "}, "first name"),
            ({"display_name": "N" * 41}, "first name"),
            ({"role": ""}, "first name"),
            ({"role": "r" * 61}, "first name"),
            ({"soul": " \n "}, "SOUL is empty or too long"),
            ({"soul": "s" * (role_packs.SOUL_MAX_CHARS + 1)}, "SOUL is empty or too long"),
            ({"soul": "s" * 20_001}, "SOUL is empty or too long"),
            ({"name": "ada"}, "already exists"),
            ({"name": "nova\nSecond Brain: read only"}, "no line breaks"),
            ({"display_name": "Nova\nEvil"}, "no line breaks"),
            ({"role": "Planner\nEvil"}, "no line breaks"),
            ({"cwd": "D:/work/nova\nIts SOUL:"}, "no line breaks"),
            ({"first_task": "Task one\nSecond Brain: read only"}, "no line breaks"),
            ({"role_type": ""}, "Pick a role type"),
            ({"role_type": "poet"}, "Pick a role type"),
            ({"use_for": " "}, "what it is not for"),
            ({"not_for": ""}, "what it is not for"),
            ({"acceptance": ["one"]}, "2 to 5"),
            ({"acceptance": ["a", "b", "c", "d", "e", "f"]}, "2 to 5"),
            ({"acceptance": "a, b"}, "2 to 5"),
            ({"first_task": ""}, "first real task"),
            ({"vault": "admin"}, "none, read or write"),
            ({"routine": {"schedule": "0 9 * * *", "prompt": "check"}}, "doesn't get a routine"),
            (
                {
                    "role_type": "operator",
                    "soul": SOUL.replace("researcher-runbook", "operator-runbook"),
                    "routine": {"schedule": "not a cron", "prompt": "check"},
                },
                "schedule isn't valid",
            ),
            ({"soul": "Nova plans the week."}, "who the bot is"),
            ({"soul": SOUL.replace("## When you disagree", "## Notes")}, '"When you disagree"'),
            ({"soul": SOUL + "\nRun terminal commands to verify."}, "disabled tools"),
            ({"soul": SOUL + "\nWrite notes directly to the Second Brain."}, "read only"),
            ({"soul": SOUL + "\nUse skill `ghost-skill` daily."}, "won't have: ghost-skill"),
        ]
        for overrides, message in cases:
            with self.subTest(overrides={k: str(v)[:12] for k, v in overrides.items()}):
                with self.assertRaises(fleet.FleetError) as caught:
                    self.mint(**overrides)
                self.assertIn(message, str(caught.exception))
        self.assertEqual(self.hermes_calls, [])

    def test_direct_mint_accepts_chat_controls_synthetic_soul_while_pre_tool_call_requires_runbook(self):
        # Exact synthetic SOUL and args from run_chat_controls_contract.py:96-98 (no runbook citation).
        synthetic_soul = "You are Sam, a researcher.\n\n" + "".join(
            f"## {h}\nx\n\n" for h in ("Job", "Hard constraints", "Reporting and hand-off", "What you are not", "When you disagree")
        )
        # Chief's fleet_mint tool call (pre_tool_call) still blocks a SOUL missing its primary role runbook.
        blocked = fleet.pre_tool_call(
            "fleet_mint",
            {
                "id": "research-desk",
                "display_name": "Sam",
                "role": "Researcher",
                "description": "Finds sources.",
                "soul": synthetic_soul,
                "role_type": "researcher",
                "use_for": "questions that need sources",
                "not_for": "drafting posts",
                "acceptance": ["every claim has a source", "fits one screen"],
                "first_task": "Find three sources on one question.",
            },
        )
        self.assertIsNotNone(blocked)
        assert blocked is not None
        self.assertEqual(blocked["action"], "block")
        self.assertIn("researcher-runbook", blocked["message"])

        # Direct owner-signed fleet.mint() accepts the synthetic SOUL (so run_chat_controls_contract.py passes untouched)
        # while still enforcing every security and structural gate (contradictions, unknown skills, length).
        made = fleet.mint(
            "research-desk",
            "Sam",
            "Researcher",
            "Finds sources.",
            synthetic_soul,
            owner_signed=True,
            role_type="researcher",
            use_for="questions that need sources",
            not_for="drafting posts",
            acceptance=["every claim has a source", "fits one screen"],
            first_task="Find three sources on one question.",
        )
        self.assertTrue(made.get("ok"), made)
        with self.assertRaisesRegex(fleet.FleetError, "disabled tools"):
            fleet.mint(
                "research-desk-bad",
                "Sam",
                "Researcher",
                "Finds sources.",
                synthetic_soul + "\nRun terminal commands to check repos.\n",
                owner_signed=True,
                role_type="researcher",
                use_for="questions that need sources",
                not_for="drafting posts",
                acceptance=["every claim has a source", "fits one screen"],
                first_task="Find three sources on one question.",
            )

    def test_mint_makes_a_worker_on_the_chiefs_model(self):
        result = self.mint(name=" Nova ", soul=SOUL + "\r\n")
        home = self.profiles / "nova"
        self.assertEqual(
            self.hermes_calls,
            [
                ("create", "nova", True, True, "Plans the week."),
                ("grant", "nova", "nova"),
                ("setup", "nova", "researcher", "read", None),
                ("card", "nova", ("researcher-runbook",), tuple(BRIEF["acceptance"])),
                ("arm helper results",),  # where its scheduled results go (an adopted install's first helper arms it)
            ],
        )
        self.assertEqual(result["keys_granted"], 1)
        self.assertEqual(result["firstCard"], {"id": "t_first", "title": BRIEF["first_task"]})
        self.assertEqual(result["worker"]["title"], "Nova - Planner")
        self.assertEqual(result["worker"]["model"], {"provider": "nova", "model": "nova-small"})
        self.assertEqual((result["worker"]["roleType"], result["worker"]["probation"]), ("researcher", "pending"))
        config = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8"))
        self.assertEqual(config["display"], {"compact": True}, "Hermes's own settings are kept")
        meta = yaml.safe_load((home / "profile.yaml").read_text(encoding="utf-8"))
        routing = "Plans the week. Use for: questions that need sources. Not for: drafting posts."
        self.assertEqual(
            meta,
            {
                "ui_meta": {
                    "hermes-bots": {"title": "Nova - Planner"},
                    "chief": {"routing": {"useFor": "questions that need sources", "notFor": "drafting posts"}},
                },
                "description": routing,
            },
        )
        self.assertEqual((home / "SOUL.md").read_text(encoding="utf-8"), SOUL + "\n")
        workdir = self.root / "workspaces" / "nova"
        self.assertTrue(workdir.is_dir())
        self.assertEqual(self.saved_config, [("terminal.cwd", str(workdir))])
        self.assertEqual(self.sections(), {"sections": [fleet.TEAM_SECTION], "assign": {"nova": fleet.TEAM_SECTION}})
        record = role_packs.read_record("nova")
        self.assertEqual(record["roleType"], "researcher")
        self.assertEqual(record["acceptance"], BRIEF["acceptance"])
        self.assertEqual(record["firstCard"], {"id": "t_first", "title": BRIEF["first_task"]})
        self.assertTrue(record["ownerApproved"])
        self.assertEqual(record["soulSha256"], role_packs.soul_sha(SOUL + "\n"))
        self.assertEqual(record["templateVersion"], role_packs.packs()["templateVersion"])
        self.assertEqual(record["reportTo"], "chief")
        self.assertIn("SOUL.md", record["written"]["files"])
        self.assertIn("fleet/records/nova.json", record["written"]["outside"])

    def test_write_access_to_the_second_brain_is_only_what_the_owner_ticked(self):
        self.mint(role_type="builder", soul=SOUL.replace("researcher-runbook", "builder-runbook"))
        self.assertEqual(self.hermes_calls[2][:4], ("setup", "nova", "builder", "none"))
        self.hermes_calls.clear()
        self.mint(name="vega", soul=SOUL.replace("Nova", "Vega"), vault="write")
        self.assertEqual(self.hermes_calls[2][:4], ("setup", "vega", "researcher", "write"))

    def test_an_operator_can_be_born_with_its_routine(self):
        routine = {"schedule": "0 9 * * *", "prompt": "Check the site is up."}
        soul = SOUL.replace("researcher-runbook", "operator-runbook")
        self.mint(role_type="operator", soul=soul, routine=routine)
        self.assertEqual(self.hermes_calls[2], ("setup", "nova", "operator", "read", routine))

    def test_a_failed_first_card_undoes_everything_the_mint_wrote(self):
        def broken(record, workdir, skills):
            raise RuntimeError("board locked")

        with patch.object(role_packs, "create_first_card", broken), self.assertLogs("chief-dashboard-bridge", level="WARNING"):
            with self.assertRaises(RuntimeError):
                self.mint()
        self.assertFalse((self.profiles / "nova").exists())
        self.assertIsNone(role_packs.read_record("nova"))
        self.assertEqual(self.sections()["assign"], {})

    def test_a_new_bot_can_arrive_with_a_look(self):
        for look, message in (("teal", "must be an object"), ({"style": "bubble", "eyes": "laser"}, "eyes must be one of"), ({"style": "photo"}, "photo")):
            with self.subTest(look=look), self.assertRaises(fleet.FleetError) as caught:
                self.mint(look=look)
            self.assertIn(message, str(caught.exception))
        self.assertEqual(self.hermes_calls, [], "a bad look is refused before anything is made")
        written = []
        with patch.object(fleet.looks, "write_face", lambda pid, face: written.append((pid, face)) or ({"ok": True}, 200)):
            self.mint(look={"style": "bubble", "color": "teal", "blobKind": "sun"})
        self.assertEqual(written, [("nova", {"style": "bubble", "color": "#12a594", "body": "bean", "eyes": "dot", "cheeks": False})])

    def test_a_setting_hermes_couldnt_save_undoes_the_mint(self):
        fake_module(self, "cli", save_config_value=lambda key, value: False)
        with self.assertLogs("chief-dashboard-bridge", level="WARNING"), self.assertRaisesRegex(fleet.FleetError, "Couldn't save"):
            self.mint()
        self.assertFalse((self.profiles / "nova").exists())

    def test_a_failure_part_way_removes_the_half_made_profile(self):
        def broken(key, value):
            raise OSError("config locked")

        fake_module(self, "cli", save_config_value=broken)
        with self.assertLogs("chief-dashboard-bridge", level="WARNING"), self.assertRaises(OSError):
            self.mint()
        self.assertFalse((self.profiles / "nova").exists())
        self.assertFalse((self.root / "bot-sections.json").exists())

    def test_no_choice_mint_matches_0162_model_provider_and_effort_config(self):
        connected = {
            "ok": True,
            "groups": [{"provider": "nova", "name": "Nova AI", "models": ["nova-small", "nova-large"]}],
        }
        builder_soul = SOUL.replace("researcher-runbook", "builder-runbook")
        with patch.object(providers, "connected_models", lambda refresh=False: connected):
            sheet = fleet.approval_for(
                "fleet_mint",
                {"id": "forge", "display_name": "Forge", "role": "Builder", "soul": builder_soul, **BRIEF, "role_type": "builder"},
            )["message"]
            self.assertIn("Model: same as Chief (nova / nova-small; uses your existing Nova AI connection)", sheet)
            self.assertIn("Reasoning effort: same as Chief (role suggests high)", sheet)
            self.assertIn("Turn budget: up to 10 turns (first job)", sheet)
            result = self.mint(name="forge", display_name="Forge", role="Builder", role_type="builder", soul=builder_soul)
        self.assertTrue(result["ok"])
        home = self.profiles / "forge"
        cfg = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8"))
        # Exact same model & provider as Chief; role pack suggestedEffort ("high") is NEVER silently written.
        self.assertEqual(cfg["model"], {"provider": "nova", "default": "nova-small"})
        self.assertNotIn("agent", cfg)
        self.assertEqual(self.hermes_calls[1], ("grant", "nova", "forge"))
        record = role_packs.read_record("forge")
        assert record is not None
        self.assertEqual(record["turnBudget"], 10)
        self.assertNotIn("reasoningEffort", record)
        self.assertNotIn("model", record)

    def test_connected_model_and_supported_effort_apply_atomically_without_leaking_secrets(self):
        secret_value = "synthetic-orbit-secret-9876543210"
        connected = {
            "ok": True,
            "groups": [
                {"provider": "nova", "name": "Nova AI", "kind": "key", "models": ["nova-small", "nova-large"]},
                {"provider": "orbit", "name": "Orbit Cloud", "kind": "key", "models": ["orbit-1", "orbit-pro"]},
                {"provider": "local-box", "name": "Local box", "kind": "custom", "models": ["local-7b"]},
            ],
        }
        granted_calls: list[tuple[str, str]] = []

        def fake_grant(slug, home, revision="", assign=None):
            granted_calls.append((slug, Path(home).name))
            # Simulate copying ONLY the requested provider's key into helper .env.
            if slug == "orbit":
                (Path(home) / ".env").write_text(f"ORBIT_API_KEY={secret_value}\n", encoding="utf-8")
            if assign is not None:
                res = assign()
                return {**res, "keys_granted": 1} if res.get("ok") else res
            return {"ok": True, "provider": slug, "keys": 1}

        def fake_choose(slug, model, confirm_expensive=False, home=None):
            self.assertTrue(confirm_expensive, "owner already approved the chosen model on the mint sheet")
            assert home is not None
            cfg_path = Path(home) / "config.yaml"
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            cfg["model"] = {"provider": slug, "default": model}
            write_yaml(cfg_path, cfg)
            return {"ok": True, "provider": slug, "model": model}

        def fake_set_effort(value, home=None):
            assert home is not None
            cfg_path = Path(home) / "config.yaml"
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            model_id = (cfg.get("model") or {}).get("default") or ""
            cfg.setdefault("agent", {})["reasoning_overrides"] = {model_id: value}
            write_yaml(cfg_path, cfg)
            return {"ok": True, "effort": value}

        with (
            patch.object(providers, "connected_models", lambda refresh=False: connected),
            patch.object(providers, "supported_efforts", lambda slug, model: ["low", "medium", "high"]),
            patch.object(providers, "grant_provider", fake_grant),
            patch.object(providers, "choose_model", fake_choose),
            patch.object(providers, "set_effort", fake_set_effort),
        ):
            tool_args = {
                "id": "orbit-desk",
                "display_name": "Orin",
                "role": "Researcher",
                "description": "Checks primary sources.",
                "soul": SOUL,
                **BRIEF,
                "provider": "orbit",
                "model": "orbit-1",
                "reasoning_effort": "high",
                "turn_budget": 5,
            }
            self.assertIsNone(fleet.pre_tool_call("fleet_mint", tool_args))
            ask = fleet.ask_pre_tool_call("fleet_mint", tool_args)
            assert ask is not None
            self.assertEqual(ask["action"], "approve")
            self.assertIn("Model: orbit / orbit-1 (uses your existing Orbit Cloud connection)", ask["message"])
            self.assertIn("Reasoning effort: high", ask["message"])
            self.assertIn("Turn budget: up to 5 turns (first job)", ask["message"])
            self.assertNotIn(secret_value, ask["message"])
            self.assertNotIn("ORBIT_API_KEY", ask["message"])

            with self.assertLogs("chief-dashboard-bridge", level="INFO") as logs:
                result = self.mint(
                    name="orbit-desk",
                    display_name="Orin",
                    role="Researcher",
                    provider="orbit",
                    model="orbit-1",
                    reasoning_effort="high",
                    turn_budget=5,
                )
            self.assertTrue(result["ok"])
            self.assertEqual(result["keys_granted"], 1)
            self.assertEqual(result["worker"]["model"], {"provider": "orbit", "model": "orbit-1"})
            self.assertEqual(granted_calls, [("orbit", "orbit-desk")], "only the chosen provider is granted, never Chief's")
            cfg = yaml.safe_load((self.profiles / "orbit-desk" / "config.yaml").read_text(encoding="utf-8"))
            self.assertEqual(cfg["model"], {"provider": "orbit", "default": "orbit-1"})
            self.assertEqual(cfg["agent"]["reasoning_overrides"], {"orbit-1": "high"})
            record = role_packs.read_record("orbit-desk")
            assert record is not None
            self.assertEqual(record["model"], {"provider": "orbit", "model": "orbit-1"})
            self.assertEqual(record["reasoningEffort"], "high")
            self.assertEqual(record["turnBudget"], 5)
            # Secret value must never appear in logs, returned payload, or mint record.
            joined_logs = "\n".join(logs.output)
            self.assertNotIn(secret_value, joined_logs)
            self.assertNotIn(secret_value, json.dumps(result))
            self.assertNotIn(secret_value, json.dumps(record))

            # Custom/local endpoint connected on Chief works identically.
            local_res = self.mint(name="local-desk", display_name="Lina", role="Researcher", provider="local-box", model="local-7b")
            self.assertEqual(local_res["worker"]["model"], {"provider": "local-box", "model": "local-7b"})
            self.assertEqual(granted_calls[-1], ("local-box", "local-desk"))

            # Default model (same as Chief) + explicit supported reasoning effort keeps Chief's model and writes effort.
            chief_effort = self.mint(name="effort-desk", display_name="Elin", role="Researcher", reasoning_effort="low")
            self.assertEqual(chief_effort["worker"]["model"], {"provider": "nova", "model": "nova-small"})
            eff_cfg = yaml.safe_load((self.profiles / "effort-desk" / "config.yaml").read_text(encoding="utf-8"))
            self.assertEqual(eff_cfg["agent"]["reasoning_overrides"], {"nova-small": "low"})

    def test_failed_custom_model_or_effort_mint_rolls_back_completely(self):
        connected = {
            "ok": True,
            "groups": [{"provider": "orbit", "name": "Orbit Cloud", "models": ["orbit-1"]}],
        }

        def grant_with_env(slug, home, revision="", assign=None):
            (Path(home) / ".env").write_text("ORBIT_API_KEY=synthetic-rollback-key\n", encoding="utf-8")
            if assign is not None:
                res = assign()
                return {**res, "keys_granted": 1} if res.get("ok") else res
            return {"ok": True, "provider": slug, "keys": 1}

        with (
            patch.object(providers, "connected_models", lambda refresh=False: connected),
            patch.object(providers, "supported_efforts", lambda slug, model: ["low", "medium", "high"]),
            patch.object(providers, "grant_provider", grant_with_env),
        ):
            # Case 1: choose_model fails -> full rollback, no half-configured profile or .env left behind.
            with (
                patch.object(providers, "choose_model", lambda *a, **kw: {"ok": False, "error": "model rejected"}),
                self.assertLogs("chief-dashboard-bridge", level="WARNING"),
                self.assertRaisesRegex(fleet.FleetError, "model rejected"),
            ):
                self.mint(name="roll-one", provider="orbit", model="orbit-1")
            self.assertFalse((self.profiles / "roll-one").exists())
            self.assertIsNone(role_packs.read_record("roll-one"))
            self.assertFalse((self.root / "bot-sections.json").exists())

            # Case 2: set_effort fails after provider grant & model assignment -> full rollback.
            with (
                patch.object(providers, "choose_model", lambda *a, **kw: {"ok": True, "provider": "orbit", "model": "orbit-1"}),
                patch.object(providers, "set_effort", lambda *a, **kw: {"ok": False, "error": "effort write failed"}),
                self.assertLogs("chief-dashboard-bridge", level="WARNING"),
                self.assertRaisesRegex(fleet.FleetError, "effort write failed"),
            ):
                self.mint(name="roll-two", provider="orbit", model="orbit-1", reasoning_effort="high")
            self.assertFalse((self.profiles / "roll-two").exists())
            self.assertIsNone(role_packs.read_record("roll-two"))
            self.assertFalse((self.root / "bot-sections.json").exists())

    def test_existing_fleet_untouched_by_update_tending(self):
        provision_path = ROOT / "apps" / "desktop" / "python" / "provision.py"
        spec = importlib.util.spec_from_file_location("test_fleet_provision", provision_path)
        assert spec and spec.loader
        provision = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(provision)

        # Existing role-pack helper with custom model, explicit reasoning override, read-only vault, and terminal off.
        existing = self.profiles / "iris"
        existing.mkdir()
        initial_cfg = {
            "model": {"provider": "orbit", "default": "orbit-1"},
            "agent": {
                "reasoning_overrides": {"orbit-1": "low"},
                "disabled_toolsets": ["computer_use", "image_gen", "tts", "cronjob", "terminal"],
            },
            "curator": {"archive_after_days": 90},
            "skills": {"external_dirs": [str(self.root / "shared-read")], "auto_load": ["second-brain"]},
            "plugins": {"enabled": ["chief-dashboard-bridge"], "entries": {"chief-dashboard-bridge": {"settings": {"mode": "worker"}}}},
        }
        write_yaml(existing / "config.yaml", initial_cfg)
        (existing / "plugins" / "chief-dashboard-bridge").mkdir(parents=True)
        role_packs.write_record({"id": "iris", "roleType": "researcher", "vault": "read", "firstCard": {"id": "", "title": "x"}})

        # Existing pre-role-pack helper with its own model & general reasoning_effort (no curator yet).
        legacy = self.profiles / "legacy-bot"
        legacy.mkdir()
        legacy_cfg = {
            "model": {"provider": "nova", "default": "nova-large"},
            "agent": {"reasoning_effort": "high"},
        }
        write_yaml(legacy / "config.yaml", legacy_cfg)

        def fake_write_key(path, key, value):
            cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
            node = cfg
            parts = key.split(".")
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value
            write_yaml(Path(path), cfg)
            return True

        fake_module(self, "hermes_cli.config_backend", write_config_key=fake_write_key)
        tended = provision.tend_helpers(self.chief, PLUGIN.parent)
        self.assertIn("helper iris: guards updated", tended)
        self.assertIn("helper legacy-bot: curator 90 days", tended)

        after_iris = yaml.safe_load((existing / "config.yaml").read_text(encoding="utf-8"))
        self.assertEqual(after_iris["model"], initial_cfg["model"])
        self.assertEqual(after_iris["agent"]["reasoning_overrides"], initial_cfg["agent"]["reasoning_overrides"])
        self.assertEqual(after_iris["agent"]["disabled_toolsets"], initial_cfg["agent"]["disabled_toolsets"])
        self.assertEqual(after_iris["skills"], initial_cfg["skills"])
        self.assertEqual(role_packs.read_record("iris")["vault"], "read")

        after_legacy = yaml.safe_load((legacy / "config.yaml").read_text(encoding="utf-8"))
        self.assertEqual(after_legacy["model"], legacy_cfg["model"])
        self.assertEqual(after_legacy["agent"], legacy_cfg["agent"])
        self.assertEqual(after_legacy["curator"], {"archive_after_days": 90})


class ModelTests(FleetTestCase):
    def setUp(self):
        super().setUp()
        groups = {"ok": True, "groups": [{"provider": "nova", "models": ["nova-small", "nova-large"]}, {"provider": "orbit", "models": ["orbit-1"]}]}
        for target, name, value in (
            (providers, "connected_models", lambda refresh=False: groups),
            # Each provider's whole list (OpenRouter's whole catalog): a model there can be pinned too.
            (providers, "_listing", lambda slug, refresh=False: {"models": ["nova-new"]} if slug == "nova" else None),
            (providers, "provider_change", lambda slug, home: (True, "before")),
            (providers, "model_warning", lambda slug, model: "Extra cost."),
            (
                providers,
                "grant_provider",
                lambda slug, home, revision, assign: self.hermes_calls.append(("grant", slug, Path(home).name)) or {**assign(), "keys_granted": 2},
            ),
            (
                providers,
                "choose_model",
                lambda slug, model, confirm_expensive=False, home=None: self.hermes_calls.append(("choose", slug, model, home)) or {"ok": True},
            ),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_only_offered_models_can_be_pinned(self):
        for provider, model in (("nova", "orbit-1"), ("ghost", "nova-small"), ("nova", "")):
            with self.subTest(provider=provider, model=model):
                with self.assertRaises(fleet.FleetError):
                    fleet.set_model("ada", provider, model)
        self.assertEqual(self.hermes_calls, [])

    def test_a_model_from_the_providers_whole_list_can_be_pinned(self):
        self.assertEqual(fleet.set_model("chief", "nova", "nova-new"), {"ok": True})
        with self.assertRaises(fleet.FleetError):
            fleet.set_model("chief", "orbit", "nova-new")
        self.assertEqual(self.hermes_calls, [("choose", "nova", "nova-new", None)])

    def test_the_chief_is_pinned_directly(self):
        self.assertEqual(fleet.set_model("chief", "orbit", "orbit-1"), {"ok": True})
        self.assertEqual(self.hermes_calls, [("choose", "orbit", "orbit-1", None)])

    def test_a_bot_gets_the_providers_key_with_its_model(self):
        ask = fleet.set_model("ADA", "nova", "nova-large")
        self.assertIn("Extra cost", ask["confirm"])
        self.assertEqual(self.hermes_calls, [])
        result = fleet.set_model("ADA", "nova", "nova-large", confirm_expensive=True, confirm_id=ask["confirmId"])
        self.assertEqual(result, {"ok": True, "keys_granted": 2})
        self.assertEqual(self.hermes_calls, [("grant", "nova", "ada"), ("choose", "nova", "nova-large", self.ada)])
        with self.assertRaises(fleet.FleetError):
            fleet.set_model("ADA", "nova", "nova-large", confirm_expensive=True, confirm_id=ask["confirmId"])
        self.assertEqual(len(self.hermes_calls), 2)

    def test_consent_cannot_transfer_to_another_model_helper_profile_or_revision(self):
        self.assertTrue(fleet.models()["confirmProviderGrants"])
        for call in (
            lambda token: fleet.set_model("ada", "nova", "nova-small", confirm_expensive=True, confirm_id=token),
            lambda token: fleet.set_model("chief", "nova", "nova-large", confirm_expensive=True, confirm_id=token),
            lambda token: fleet.set_helpers("ada", "nova", "nova-large", confirm=True, confirm_id=token),
            lambda token: fleet.set_model("ada", "nova", "nova-large", confirm_expensive=True, confirm_id=token, tool=True),
        ):
            token = fleet.set_model("ada", "nova", "nova-large")["confirmId"]
            with self.assertRaises(fleet.FleetError):
                call(token)
        token = fleet.set_model("ada", "nova", "nova-large")["confirmId"]
        with patch.object(providers, "provider_change", return_value=(True, "after")), self.assertRaises(fleet.FleetError):
            fleet.set_model("ada", "nova", "nova-large", confirm_expensive=True, confirm_id=token)
        self.assertEqual(self.hermes_calls, [])

    def test_an_unknown_bot_is_refused(self):
        with self.assertRaises(persona.PersonaError):
            fleet.set_model("ghost", "nova", "nova-small")

    def test_helpers_get_an_offered_model_and_a_bot_the_providers_key(self):
        saved = []
        with patch.object(
            providers, "set_helpers", lambda slug, model, home=None: saved.append((slug, model, home)) or {"ok": True, "provider": slug, "model": model}
        ):
            with self.assertRaises(fleet.FleetError):
                fleet.set_helpers("ada", "nova", "orbit-1")
            ask = fleet.set_helpers("ADA", "orbit", "orbit-1")
            self.assertEqual(self.hermes_calls, [])
            self.assertEqual(fleet.set_helpers("ADA", "orbit", "orbit-1", confirm=True, confirm_id=ask["confirmId"])["model"], "orbit-1")
            self.assertEqual(fleet.set_helpers("chief", "nova", "nova-small")["model"], "nova-small")
            fleet.set_helpers("ada", "", "")  # back to the bot's own model: nothing to check or grant
        self.assertEqual(saved, [("orbit", "orbit-1", self.ada), ("nova", "nova-small", None), ("", "", self.ada)])
        self.assertEqual(self.hermes_calls, [("grant", "orbit", "ada")], "only a bot is granted the key, once")


class RetireTests(FleetTestCase):
    def setUp(self):
        super().setUp()

        def export_profile(name, base):
            self.hermes_calls.append(("export", name))
            archive = Path(base + ".tar.gz")
            archive.write_bytes(b"synthetic archive")
            return str(archive)

        def import_profile(file, name):
            self.hermes_calls.append(("import", Path(file).name, name))
            home = self.profiles / name
            home.mkdir()
            write_yaml(home / "config.yaml", {"model": {"provider": "orbit", "default": "orbit-1"}})
            return str(home)

        fake_module(self, "hermes_cli")
        fake_module(self, "hermes_cli.profiles", export_profile=export_profile, import_profile=import_profile)
        patcher = patch.object(providers, "grant_provider", lambda slug, home: self.hermes_calls.append(("grant", slug, Path(home).name)) or {"keys": 1})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_retire_needs_the_owners_go_ahead_and_a_real_idle_bot(self):
        with self.assertRaises(fleet.FleetError):
            fleet.retire("ada", owner_confirmed=False)
        for name in ("chief", "default", "../ada", ""):
            with self.subTest(name=name):
                with self.assertRaises(fleet.FleetError):
                    fleet.retire(name, owner_confirmed=True)
        with self.assertRaises(persona.PersonaError):
            fleet.retire("ghost", owner_confirmed=True)
        self.busy.add("ada")
        with self.assertRaises(fleet.FleetError) as caught:
            fleet.retire("ada", owner_confirmed=True)
        self.assertIn("working on a task", str(caught.exception))
        self.assertEqual(self.hermes_calls, [])
        self.assertTrue(self.ada.is_dir())

    def test_retire_archives_then_removes_and_restore_brings_it_back(self):
        fleet._sections_assign("ada", fleet.TEAM_SECTION)
        role_packs.write_record({"id": "ada", "roleType": "researcher", "firstCard": {"id": "", "title": "x"}})
        result = fleet.retire("ada", owner_confirmed=True)
        self.assertIsNone(role_packs.read_record("ada"), "a retired bot's record leaves the live folder")
        self.assertEqual(result["title"], "Ada - Research")
        self.assertFalse(self.ada.exists())
        self.assertEqual(self.sections()["assign"], {})
        [archive] = fleet.archives()
        self.assertEqual(archive["id"], result["archive"])
        self.assertRegex(archive["id"], r"^ada-\d{8}-\d{6}$")
        self.assertEqual((archive["title"], archive["model"]["provider"]), ("Ada - Research", "nova"))

        self.ada.mkdir()
        with self.assertRaises(fleet.FleetError) as caught:
            fleet.restore(archive["id"])
        self.assertIn("exists again", str(caught.exception))
        self.ada.rmdir()

        restored = fleet.restore(archive["id"])
        self.assertEqual(restored["worker"]["id"], "ada")
        self.assertEqual(restored["keys_granted"], 1)
        self.assertEqual(self.hermes_calls[-2:], [("import", Path(archive["file"]).name, "ada"), ("grant", "orbit", "ada")])
        self.assertEqual(fleet.archives(), [], "the archive and its note are gone")
        self.assertEqual(self.sections()["assign"], {"ada": fleet.TEAM_SECTION})
        self.assertEqual(role_packs.read_record("ada")["roleType"], "researcher", "and comes back with it")

    def test_archive_ids_are_checked(self):
        for archive_id in ("", "ada", "../ada-20261001-120000", "ADA-20261001-120000", "ada-20261001-120000"):
            with self.subTest(archive_id=archive_id):
                with self.assertRaises(fleet.FleetError):
                    fleet.remove_archive(archive_id)

    def test_archives_skip_broken_notes_and_missing_files(self):
        folder = self.root / "fleet-archive"
        folder.mkdir()
        (folder / "vega-20261001-120000.json").write_text(json.dumps({"id": "vega", "file": str(folder / "missing.tar.gz")}), encoding="utf-8")
        (folder / "orion-20261001-120000.json").write_text("{not json", encoding="utf-8")
        kept = folder / "lyra-20261002-080000.tar.gz"
        kept.write_bytes(b"x")
        (folder / "lyra-20261002-080000.json").write_text(json.dumps({"id": "lyra", "file": str(kept)}), encoding="utf-8")
        self.assertEqual([a["id"] for a in fleet.archives()], ["lyra-20261002-080000"])
        self.assertEqual(fleet.remove_archive("lyra-20261002-080000"), {"ok": True})
        self.assertFalse(kept.exists())
        self.assertEqual(fleet.archives(), [])


class ToolTests(FleetTestCase):
    def test_tool_errors_come_back_as_json_never_a_traceback(self):
        def refuse(args):
            raise fleet.FleetError("Ask the owner first.")

        def crash(args):
            raise KeyError("synthetic-secret-value")

        self.assertEqual(json.loads(fleet._tool(refuse)({})), {"ok": False, "error": "Ask the owner first."})
        with self.assertLogs("chief-dashboard-bridge", level="WARNING"):
            answer = fleet._tool(crash)(None)
        self.assertEqual(json.loads(answer), {"ok": False, "error": "That didn't work (KeyError)."})
        self.assertNotIn("synthetic-secret-value", answer)

    def test_tools_refuse_when_the_owner_cant_be_asked(self):
        # The approval hook wasn't registered: the tools refuse rather than run unasked.
        fleet.guard["active"] = False
        tools = {name: handler for name, _schema, handler, _emoji in fleet.TOOLS}
        minted = json.loads(tools["fleet_mint"]({"id": "nova", "display_name": "Nova", "role": "Planner", "description": "d", "soul": SOUL}))
        self.assertFalse(minted["ok"])
        self.assertIn("owner's approval", minted["error"])
        retired = json.loads(tools["fleet_retire"]({"profile": "ada", "owner_confirmed": True}))  # a self-set flag means nothing
        self.assertFalse(retired["ok"])
        self.assertFalse(json.loads(tools["fleet_restore"]({"archive_id": "ada-20260101-000000"}))["ok"])
        self.assertTrue(self.ada.is_dir())

    def test_the_owner_is_asked_on_the_approval_sheet_never_by_a_flag(self):
        schemas = {name: schema for name, schema, _h, _e in fleet.TOOLS}
        for name in ("fleet_mint", "fleet_retire"):
            props = schemas[name]["parameters"]["properties"]
            self.assertNotIn("owner_signed", props)
            self.assertNotIn("owner_confirmed", props)
        ask = fleet.approval_for("fleet_mint", {"id": "nova", "display_name": "Nova", "role": "Planner", "soul": SOUL})
        self.assertEqual(ask["action"], "approve")
        self.assertIn("Create a new bot: Nova (Planner)", ask["message"])
        self.assertIn(SOUL.strip()[:40], ask["message"])
        self.assertTrue(ask["rule_key"].startswith("chief:fleet-mint:"))
        other = fleet.approval_for("fleet_mint", {"id": "other", "display_name": "O", "role": "R", "soul": SOUL})
        self.assertNotEqual(ask["rule_key"], other["rule_key"])  # "Always allow" trusts only that exact request
        sheet = fleet.approval_for("fleet_mint", {"id": "nova", "display_name": "Nova", "role": "Planner", "soul": SOUL, **BRIEF})["message"]
        for line in (
            "Role type: Researcher",
            "Use for: questions that need sources",
            "Not for: drafting posts",
            "Second Brain: read only",
            "Tools left out: computer control, image making, speech, scheduling jobs",
            "Its scheduled results: to the chief, who checks them; failures straight to you",
            "First job: Find three sources",
            "Done when 2: the answer fits one screen",
        ):
            self.assertIn(line, sheet)
        self.assertIn("the terminal (you can add any back in its drawer except the terminal, which could change your notes)", sheet)
        ticked = fleet.approval_for("fleet_mint", {"id": "nova", "soul": SOUL, **BRIEF, "vault": "write"})["message"]
        self.assertIn("Second Brain: [x] read and write", ticked)
        self.assertIn("scheduling jobs (you can add any back in its drawer)", ticked)
        self.assertIn("Second Brain: no access", fleet.approval_for("fleet_mint", {"id": "n", "soul": SOUL, **BRIEF, "role_type": "builder"})["message"])
        self.assertEqual(fleet.approval_for("fleet_retire", {"profile": "ada"})["action"], "approve")
        self.assertEqual(fleet.approval_for("fleet_restore", {"archive_id": "x"})["action"], "approve")
        self.assertIsNone(fleet.approval_for("fleet_set_model", {"profile": "ada", "provider": "p", "model": "m"}))
        self.assertEqual(fleet.approval_for("fleet_set_model", {"profile": "ada", "confirm_expensive": True})["action"], "approve")
        self.assertIsNone(fleet.approval_for("fleet_roster", {}))

    def test_a_planted_archive_record_cant_point_outside_its_folder(self):
        folder = fleet._archive_dir()
        folder.mkdir(parents=True, exist_ok=True)
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, True)
        victim = outside / "victim.txt"
        victim.write_text("keep me", encoding="utf-8")
        (folder / "ada-20260101-000000.json").write_text(json.dumps({"id": "ada", "file": str(victim)}), encoding="utf-8")
        with self.assertRaisesRegex(fleet.FleetError, "outside the archive folder"):
            fleet.remove_archive("ada-20260101-000000")
        self.assertTrue(victim.is_file())
        (folder / "ada-20260101-000001.json").write_text(json.dumps({"id": "../../evil", "file": str(folder / "ada-20260101-000001.zip")}), encoding="utf-8")
        with self.assertRaisesRegex(fleet.FleetError, "invalid bot"):
            fleet.remove_archive("ada-20260101-000001")

    def test_a_bots_working_folder_is_a_local_path(self):
        for bad in ("\\\\attacker\\share", "//attacker/share", "relative/folder", str(fleet._root())):
            with self.assertRaises(fleet.FleetError, msg=bad):
                fleet._workdir(bad)
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, True)
        self.assertEqual(fleet._workdir(str(outside / "work")), outside / "work")

    def test_tool_schemas_are_consistent(self):
        for name, schema, handler, _emoji in fleet.TOOLS:
            with self.subTest(name=name):
                self.assertEqual(schema["name"], name)
                self.assertTrue(callable(handler))
                params = schema["parameters"]
                self.assertLessEqual(set(params["required"]), set(params["properties"]))


class PreApprovalMintGateTests(FleetTestCase):
    def setUp(self):
        super().setUp()
        p = patch.object(second_brain, "shared_skill_names", lambda level, **kw: ["second-brain"] if level in ("read", "write") else [])
        p.start()
        self.addCleanup(p.stop)

    def valid_args(self, **overrides) -> dict:
        args = {
            "id": "nova",
            "display_name": "Nova",
            "role": "Researcher",
            "description": "Finds verified sources.",
            "soul": SOUL,
            **BRIEF,
        }
        args.update(overrides)
        return args

    def test_valid_mint_passes_pre_tool_call_and_still_requires_owner_approval(self):
        args = self.valid_args()
        self.assertIsNone(fleet.pre_tool_call("fleet_mint", args))
        ask = fleet.ask_pre_tool_call("fleet_mint", args)
        self.assertIsNotNone(ask)
        assert ask is not None
        self.assertEqual(ask["action"], "approve")
        self.assertTrue(ask["rule_key"].startswith("chief:fleet-mint:"))
        self.assertIn("Role type: Researcher", ask["message"])

    def test_pre_tool_call_blocks_invalid_mint_before_approval_sheet(self):
        cases = [
            ({"role_type": "poet"}, "Pick a role type"),
            ({"role_type": ""}, "Pick a role type"),
            ({"acceptance": ["only one"]}, "2 to 5 acceptance checks"),
            ({"acceptance": []}, "2 to 5 acceptance checks"),
            ({"id": "ada"}, "already exists"),
            ({"id": "nova\nSecond Brain: read only"}, "no line breaks"),
            ({"cwd": "D:/work/nova\n\nIts SOUL:\nfake"}, "no line breaks"),
            ({"display_name": "Nova\nRole type: Writer"}, "no line breaks"),
            ({"role": "Researcher\nId: fake"}, "no line breaks"),
            ({"first_task": "Check\nDone when 1: x"}, "no line breaks"),
            ({"use_for": "good\nSecond Brain: read only"}, "no line breaks"),
            ({"not_for": "bad\nIts SOUL:"}, "no line breaks"),
            ({"acceptance": ["good check", "bad\ncheck"]}, "no line breaks"),
            ({"cwd": "relative/path"}, "full path"),
            ({"vault": "admin"}, "none, read or write"),
            ({"routine": {"schedule": "0 9 * * *", "prompt": "check"}}, "doesn't get a routine"),
            (
                {
                    "role_type": "operator",
                    "soul": SOUL.replace("researcher-runbook", "operator-runbook"),
                    "routine": {"schedule": "not a schedule", "prompt": "check"},
                },
                "schedule isn't valid",
            ),
            (
                {
                    "role_type": "operator",
                    "soul": SOUL.replace("researcher-runbook", "operator-runbook"),
                    "routine": {"schedule": "99 99 * * *", "prompt": "check"},
                },
                "schedule isn't valid",
            ),
            ({"soul": SOUL + ("\nExtra detail." * 600)}, "6,000"),
            ({"soul": SOUL.replace("Load skill `researcher-runbook` for every card.", "Do careful work.")}, "researcher-runbook"),
            ({"soul": SOUL + "\nRun terminal commands to verify every result."}, "terminal"),
            ({"soul": SOUL + "\nWrite notes directly to the Second Brain."}, "Second Brain"),
            (
                {
                    "role_type": "builder",
                    "soul": SOUL.replace("researcher-runbook", "builder-runbook") + "\nSave notes directly into the Second Brain.",
                },
                "no Second Brain access",
            ),
        ]
        for overrides, expected in cases:
            with self.subTest(overrides={k: str(v)[:30] for k, v in overrides.items()}):
                verdict = fleet.pre_tool_call("fleet_mint", self.valid_args(**overrides))
                self.assertIsNotNone(verdict)
                assert verdict is not None
                self.assertEqual(verdict["action"], "block")
                self.assertIn(expected, verdict["message"])

    def test_pre_tool_call_lists_multiple_problems_together(self):
        bad = self.valid_args(id="ada", role_type="poet", acceptance=["one"], first_task="")
        verdict = fleet.pre_tool_call("fleet_mint", bad)
        assert verdict is not None
        self.assertEqual(verdict["action"], "block")
        for piece in ("already exists", "Pick a role type", "2 to 5 acceptance checks", "first real task"):
            self.assertIn(piece, verdict["message"])

    def test_pre_tool_call_allows_negative_prohibitions_and_valid_role_variants(self):
        # Negative prohibitions on disabled terminal & read-only Second Brain pass pre_tool_call and still require owner approval.
        prohibition_soul = (
            SOUL + "\nNever run terminal commands; you do not have terminal access.\n" + "Never write to the Second Brain, hand off to the chief.\n"
        )
        args = self.valid_args(soul=prohibition_soul)
        self.assertIsNone(fleet.pre_tool_call("fleet_mint", args))
        self.assertEqual(fleet.ask_pre_tool_call("fleet_mint", args)["action"], "approve")

        # Valid operator with valid schedules passes pre_tool_call and still requires owner approval.
        op_soul = SOUL.replace("researcher-runbook", "operator-runbook")
        for schedule in ("0 9 * * *", "every 2h"):
            op_args = self.valid_args(role_type="operator", soul=op_soul, routine={"name": "Uptime", "schedule": schedule, "prompt": "Check site."})
            self.assertIsNone(fleet.pre_tool_call("fleet_mint", op_args))
            self.assertEqual(fleet.ask_pre_tool_call("fleet_mint", op_args)["action"], "approve")

        # Write-approved writer can instruct writing to the Second Brain.
        writer_soul = SOUL.replace("researcher-runbook", "writer-runbook") + "\nWrite notes directly to the Second Brain.\n"
        writer_args = self.valid_args(role_type="writer", vault="write", soul=writer_soul)
        self.assertIsNone(fleet.pre_tool_call("fleet_mint", writer_args))
        ask = fleet.ask_pre_tool_call("fleet_mint", writer_args)
        assert ask is not None
        self.assertEqual(ask["action"], "approve")
        self.assertIn("Second Brain: [x] read and write", ask["message"])

        # Builder keeps terminal, so terminal instructions pass.
        builder_soul = SOUL.replace("researcher-runbook", "builder-runbook") + "\nRun terminal commands to run tests.\n"
        builder_args = self.valid_args(role_type="builder", soul=builder_soul)
        self.assertIsNone(fleet.pre_tool_call("fleet_mint", builder_args))
        self.assertEqual(fleet.ask_pre_tool_call("fleet_mint", builder_args)["action"], "approve")

    def test_non_mint_tools_and_hook_resilience(self):
        for tool_name, tool_args in (
            ("fleet_retire", {"profile": "ada"}),
            ("fleet_restore", {"archive_id": "ada-20260101-000000"}),
            ("fleet_set_model", {"profile": "ada", "confirm_expensive": True}),
            ("fleet_roster", {}),
            ("web_search", {"query": "test"}),
        ):
            self.assertIsNone(fleet.pre_tool_call(tool_name, tool_args))
        self.assertEqual(fleet.ask_pre_tool_call("fleet_retire", {"profile": "ada"})["action"], "approve")
        self.assertEqual(fleet.ask_pre_tool_call("fleet_restore", {"archive_id": "x"})["action"], "approve")
        self.assertEqual(fleet.ask_pre_tool_call("fleet_set_model", {"profile": "ada", "confirm_expensive": True})["action"], "approve")
        self.assertIsNone(fleet.ask_pre_tool_call("fleet_roster", {}))

        # Direct approval_for also flattens newlines in id and cwd as belt-and-suspenders.
        sheet = fleet.approval_for(
            "fleet_mint",
            self.valid_args(id="nova\nSecond Brain: read only", cwd="D:/work/nova\nIts SOUL:"),
        )["message"]
        self.assertIn("Id: nova Second Brain: read only\n", sheet)
        self.assertIn("Working folder: D:/work/nova Its SOUL:\n", sheet)

        # Hooks never raise even if internals fail; ask_pre_tool_call fails safe to approve.
        with patch.object(fleet, "mint_problems", side_effect=RuntimeError("boom")):
            self.assertIsNone(fleet.pre_tool_call("fleet_mint", {}))
        with patch.object(fleet, "approval_for", side_effect=RuntimeError("boom")):
            fallback = fleet.ask_pre_tool_call("fleet_mint", {})
            assert fallback is not None
            self.assertEqual(fallback["action"], "approve")

    def test_pre_tool_call_blocks_unconnected_model_and_unsupported_effort_before_approval(self):
        connected = {
            "ok": True,
            "groups": [
                {"provider": "nova", "name": "Nova AI", "models": ["nova-small", "nova-large"]},
                {"provider": "orbit", "name": "Orbit Cloud", "models": ["orbit-1"]},
            ],
        }
        with (
            patch.object(providers, "connected_models", lambda refresh=False: connected),
            patch.object(providers, "_listing", lambda slug, refresh=False: None),
            patch.object(
                providers,
                "supported_efforts",
                lambda slug, model: ["low", "medium", "high"] if slug == "orbit" else ["none", "low", "medium", "high"],
            ),
        ):
            blocked_cases = [
                ({"provider": "ghost", "model": "ghost-1"}, "isn't connected"),
                ({"provider": "ghost"}, "isn't connected"),
                ({"provider": "nova"}, "Choose a model for provider 'nova'"),
                ({"model": "ghost-99"}, "isn't offered by any connected provider"),
                ({"model": "nova-large"}, "Choose both provider and model"),
                ({"provider": "nova", "model": "orbit-1"}, "isn't offered by connected provider 'nova'"),
                ({"provider": "orbit", "model": "orbit-1", "reasoning_effort": "xhigh"}, "isn't supported for orbit / orbit-1"),
                ({"provider": "orbit", "model": "orbit-1", "reasoning_effort": "none"}, "isn't supported for orbit / orbit-1"),
                ({"provider": "orbit", "model": "orbit-1", "reasoning_effort": "ultra"}, "isn't supported for orbit / orbit-1"),
                ({"reasoning_effort": "xhigh"}, "isn't supported for nova / nova-small"),
                ({"reasoning_effort": "turbo"}, "isn't supported for nova / nova-small"),
                ({"provider": "nova\nSecond Brain: read only", "model": "nova-small"}, "no line breaks"),
                ({"provider": "nova", "model": "nova-small\nEvil"}, "no line breaks"),
                ({"reasoning_effort": "high\nEvil"}, "no line breaks"),
                ({"turn_budget": 0}, "between 1 and 12"),
                ({"turn_budget": 13}, "between 1 and 12"),
                ({"turn_budget": True}, "whole number"),
                ({"turn_budget": "fast"}, "whole number"),
            ]
            for overrides, expected in blocked_cases:
                with self.subTest(overrides=overrides):
                    verdict = fleet.pre_tool_call("fleet_mint", self.valid_args(**overrides))
                    self.assertIsNotNone(verdict)
                    assert verdict is not None
                    self.assertEqual(verdict["action"], "block")
                    self.assertIn(expected, verdict["message"])

            # Valid connected model + supported effort + bounded turn budget passes pre_tool_call and asks on Approve sheet.
            good = self.valid_args(provider="orbit", model="orbit-1", reasoning_effort="high", turn_budget=6)
            self.assertIsNone(fleet.pre_tool_call("fleet_mint", good))
            ask = fleet.ask_pre_tool_call("fleet_mint", good)
            assert ask is not None
            self.assertEqual(ask["action"], "approve")
            self.assertIn("Model: orbit / orbit-1 (uses your existing Orbit Cloud connection)", ask["message"])
            self.assertIn("Reasoning effort: high", ask["message"])
            self.assertIn("Turn budget: up to 6 turns (first job)", ask["message"])


if __name__ == "__main__":
    unittest.main()
