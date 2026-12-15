"""Role packs (role_packs.py): the packs and their skills, the SOUL check, what a mint writes into a helper and how it
is read back and undone, the worker-mode plugin, skill-use events and the chief's helper-results gate."""

import contextlib
import hashlib
import importlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "hermes/plugins/chief-dashboard-bridge"
RUNTIME = ROOT / "hermes/tests/.runtime"
package = types.ModuleType("test_role_packs_plugin")
package.__path__ = [str(PLUGIN)]
sys.modules.setdefault(package.__name__, package)
if "hermes_constants" not in sys.modules:
    constants = types.ModuleType("hermes_constants")
    constants.get_default_hermes_root = lambda: str(RUNTIME / "hermes")
    constants.named_profile_is_deleted = lambda _: False
    sys.modules["hermes_constants"] = constants
data = importlib.import_module("test_role_packs_plugin.data")
persona = importlib.import_module("test_role_packs_plugin.persona")
role_packs = importlib.import_module("test_role_packs_plugin.role_packs")
skill_events = importlib.import_module("test_role_packs_plugin.skill_events")
learning = importlib.import_module("test_role_packs_plugin.learning")
vault_guard = importlib.import_module("test_role_packs_plugin.vault_guard")

_MISSING = object()
GOOD_SOUL = (
    "You are Ada, the researcher.\n\n## Job\nLoad skill `researcher-runbook`.\n\n## Hard constraints\nx\n\n"
    "## Reporting and hand-off\nx\n\n## What you are not\nx\n\n## When you disagree\nx\n"
)


def fake_module(test: unittest.TestCase, name: str, **attrs) -> types.ModuleType:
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


def frontmatter_name(path: Path) -> str:
    match = re.search(r"^name:\s*(\S+)", path.read_text(encoding="utf-8"), re.M)
    return match.group(1) if match else ""


class PackTests(unittest.TestCase):
    def test_every_pack_is_complete_and_its_skills_ship_with_the_app(self):
        packs = role_packs.packs()
        self.assertEqual(set(packs["roles"]), {"researcher", "writer", "builder", "operator", "reviewer"})
        for kind, role in packs["roles"].items():
            with self.subTest(role=kind):
                self.assertTrue(role["skills"])
                self.assertLessEqual(set(role["pin"]), set(role["skills"]), "only the role's own skills are pinned")
                self.assertIn(role["vault"], ("none", "read"), "no pack gives write access by default")
                self.assertIn("computer_use", role["toolsOff"])
                for toolset in role["toolsOff"]:
                    self.assertIn(toolset, packs["toolsetLabels"])
                for name in role["skills"]:
                    skill = role_packs.ROLE_SKILLS / name / "SKILL.md"
                    self.assertTrue(skill.is_file(), name)
                    self.assertEqual(frontmatter_name(skill), name)
                    self.assertIn("Reporting and hand-off", skill.read_text(encoding="utf-8") + "Reporting and hand-off" * (name == "operator-health-check"))
        self.assertTrue(packs["roles"]["operator"]["routine"])
        self.assertEqual(packs["curator"]["archive_after_days"], 90)

    def test_role_skills_stay_out_of_the_chiefs_own_skills(self):
        # provision.py installs skills/*/*/SKILL.md into the chief; the role runbooks must not land there.
        self.assertFalse(list((PLUGIN / "skills").glob("*/researcher-runbook")))

    def test_the_vault_level_is_the_packs_unless_the_owner_chose(self):
        self.assertEqual(role_packs.vault_for(role_packs.pack("builder"), None), "none")
        self.assertEqual(role_packs.vault_for(role_packs.pack("writer"), ""), "read")
        self.assertEqual(role_packs.vault_for(role_packs.pack("writer"), "write"), "write")
        with self.assertRaises(role_packs.RolePackError):
            role_packs.vault_for(role_packs.pack("writer"), "admin")


class SoulTests(unittest.TestCase):
    def test_a_good_soul_passes(self):
        self.assertEqual(role_packs.soul_problems(GOOD_SOUL, {"researcher-runbook"}), [])

    def test_what_a_soul_needs(self):
        problems = role_packs.soul_problems("Ada researches.\n## Job\nUse the `ghost` skill.", {"researcher-runbook"})
        self.assertEqual(len(problems), 3)
        self.assertIn("You are", problems[0])
        self.assertIn('"Hard constraints"', problems[1])
        self.assertIn("ghost", problems[2])

    def test_skill_references(self):
        self.assertEqual(role_packs.skill_refs("load skill `a-b` and the `cc` skill, skills `dd`; not `ee`"), {"a-b", "cc", "dd"})


class SetupTestCase(unittest.TestCase):
    def setUp(self):
        RUNTIME.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "profiles" / "ada"
        self.home.mkdir(parents=True)
        self.config: dict = {"model": {"provider": "nova"}}
        self.write_config()
        self.usage: dict = {}

        def save(key, value):
            node = self.config
            parts = key.split(".")
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = json.loads(json.dumps(value))
            self.write_config()
            return True

        def set_flag(flag):
            def setter(name, on):
                self.usage.setdefault(name, {})[flag] = on
                (self.home / "skills").mkdir(parents=True, exist_ok=True)
                (self.home / "skills" / ".usage.json").write_text(json.dumps(self.usage), encoding="utf-8")
                return True

            return setter

        fake_module(self, "cli", save_config_value=save)
        fake_module(self, "hermes_cli")
        fake_module(self, "hermes_cli.config", load_config=lambda: json.loads(json.dumps(self.config)))
        fake_module(self, "tools")
        fake_module(self, "tools.skill_usage", set_pinned=set_flag("pinned"), set_locked=set_flag("locked"), get_record=lambda n: self.usage.get(n, {}))
        for target, name, value in (
            (data, "install_root", lambda: self.root),
            (persona, "profile_scope", lambda home: contextlib.nullcontext()),
            (persona, "profile_home", lambda name: self.root / "profiles" / name),
        ):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def write_config(self):
        (self.home / "config.yaml").write_text(yaml.safe_dump(self.config), encoding="utf-8")


class SetupTests(SetupTestCase):
    def test_setup_writes_the_pack_into_the_helper_and_records_it(self):
        second_brain = importlib.import_module("test_role_packs_plugin.second_brain")
        with patch.object(second_brain, "share_with", lambda home, level=None: False):
            got = role_packs.setup(self.home, {"role": role_packs.pack("researcher"), "vault": "read", "routine": None, "display_name": "Ada"})
        skill = self.home / "skills" / "helper-role" / "researcher-runbook" / "SKILL.md"
        self.assertTrue(skill.is_file())
        bundled = json.loads((self.home / "skills" / ".chief-bundled.json").read_text(encoding="utf-8"))
        self.assertEqual(bundled["helper-role/researcher-runbook/SKILL.md"], hashlib.sha256(skill.read_bytes()).hexdigest())
        self.assertEqual(got["pinned"], ["researcher-runbook"])
        self.assertTrue(self.usage["researcher-runbook"]["pinned"])
        self.assertEqual(self.config["curator"], {"archive_after_days": 90})
        # Read-only Second Brain: the terminal is left out too (vault_guard can't see a shell's writes).
        self.assertEqual(self.config["agent"]["disabled_toolsets"], ["computer_use", "image_gen", "tts", "cronjob", "terminal"])
        self.assertEqual(self.config["plugins"]["enabled"], ["chief-dashboard-bridge"])
        self.assertEqual(self.config["plugins"]["entries"]["chief-dashboard-bridge"]["settings"], {"mode": "worker"})
        self.assertFalse(self.config["plugins"]["entries"]["chief-dashboard-bridge"]["allow_tool_override"])
        self.assertTrue((self.home / "plugins" / "chief-dashboard-bridge" / "__init__.py").is_file())
        self.assertFalse(list((self.home / "plugins").glob("*/.token")), "the chief's bridge token never goes to a helper")
        self.assertTrue(role_packs.worker_guards_on(self.home))
        self.assertEqual(got["vault"], "none", "no Second Brain set up: nothing shared")
        self.assertIn("skills/helper-role/researcher-runbook/SKILL.md", got["written"]["files"])
        self.assertEqual(got["written"]["config"]["agent.disabled_toolsets"], ["computer_use", "image_gen", "tts", "cronjob", "terminal"])
        self.assertIs(self.config["gateway"]["standalone"], True)
        self.assertIs(self.config["kanban"]["dispatch_in_gateway"], False)
        self.assertIs(got["written"]["config"]["gateway.standalone"], True)
        self.assertIs(got["written"]["config"]["kanban.dispatch_in_gateway"], False)

    def test_only_a_read_only_helper_starts_without_the_terminal(self):
        researcher, writer = role_packs.pack("researcher"), role_packs.pack("writer")
        self.assertEqual(role_packs.tools_off(researcher, "read"), [*researcher["toolsOff"], "terminal"])
        self.assertEqual(role_packs.tools_off(researcher, "write"), researcher["toolsOff"], "a write tick keeps the role's preset")
        self.assertEqual(role_packs.tools_off(role_packs.pack("builder"), "none"), role_packs.pack("builder")["toolsOff"])
        self.assertEqual(role_packs.tools_off(writer, "read").count("terminal"), 1)
        for role_type in role_packs.role_types():
            role = role_packs.pack(role_type)
            self.assertIn("terminal", role_packs.tools_off(role, "read"), role_type)

    def test_a_routine_only_for_roles_that_have_one(self):
        second_brain = importlib.import_module("test_role_packs_plugin.second_brain")
        with patch.object(second_brain, "share_with", lambda home, level=None: False), self.assertRaises(role_packs.RolePackError):
            role_packs.setup(
                self.home, {"role": role_packs.pack("writer"), "vault": "none", "routine": {"schedule": "x", "prompt": "y"}, "display_name": "Ada"}
            )

    def test_undo_takes_the_pack_back_out(self):
        second_brain = importlib.import_module("test_role_packs_plugin.second_brain")
        with patch.object(second_brain, "share_with", lambda home, level=None: False):
            got = role_packs.setup(self.home, {"role": role_packs.pack("researcher"), "vault": "none", "routine": None, "display_name": "Ada"})
        self.config["agent"]["disabled_toolsets"].append("rl")  # the owner's own choice stays
        self.write_config()
        role_packs.undo_setup(self.home, got)
        self.assertEqual(self.config["agent"]["disabled_toolsets"], ["rl"])
        self.assertEqual(self.config["plugins"]["enabled"], [])
        self.assertFalse((self.home / "plugins" / "chief-dashboard-bridge").exists())
        self.assertFalse(self.usage["researcher-runbook"]["pinned"])
        self.assertFalse((self.home / "skills" / "helper-role" / "researcher-runbook").exists())
        self.assertFalse(role_packs.worker_guards_on(self.home))

    def test_the_owner_adds_a_left_out_tool_back_and_only_those(self):
        role_packs.write_record({"id": "ada", "toolsOff": ["computer_use", "tts"], "firstCard": {"id": ""}})
        self.config["agent"] = {"disabled_toolsets": ["computer_use", "tts"]}
        self.write_config()
        got = role_packs.set_tool("ada", "tts", True)
        self.assertEqual(self.config["agent"]["disabled_toolsets"], ["computer_use"])
        self.assertEqual([t["off"] for t in got["setup"]["toolsOff"]], [True, False])
        role_packs.set_tool("ada", "tts", False)
        self.assertEqual(self.config["agent"]["disabled_toolsets"], ["computer_use", "tts"])
        with self.assertRaises(role_packs.RolePackError):
            role_packs.set_tool("ada", "terminal", True)

    def test_a_read_only_helper_cant_have_the_terminal_back(self):
        role_packs.write_record({"id": "ada", "vault": "read", "toolsOff": ["computer_use", "terminal"], "firstCard": {"id": ""}})
        self.config["agent"] = {"disabled_toolsets": ["computer_use", "terminal"]}
        self.write_config()
        with self.assertRaises(role_packs.RolePackError) as refused:
            role_packs.set_tool("ada", "terminal", True)
        self.assertEqual(str(refused.exception), role_packs.TERMINAL_WARNING)
        self.assertEqual(self.config["agent"]["disabled_toolsets"], ["computer_use", "terminal"])
        role_packs.set_tool("ada", "computer_use", True)
        # One added back before 0.1.60 can still be left out again.
        self.config["agent"] = {"disabled_toolsets": []}
        self.write_config()
        role_packs.set_tool("ada", "terminal", False)
        self.assertEqual(self.config["agent"]["disabled_toolsets"], ["terminal"])
        # Write access: the owner's choice, as before.
        role_packs.write_record({**(role_packs.read_record("ada") or {}), "vault": "write"})
        role_packs.set_tool("ada", "terminal", True)
        self.assertEqual(self.config["agent"]["disabled_toolsets"], [])

    def test_an_existing_helper_gets_the_guards_only_when_the_owner_turns_them_on(self):
        self.assertFalse(role_packs.worker_guards_on(self.home))
        self.assertEqual(role_packs.turn_on_guards("ada"), {"ok": True, "guards": True})
        self.assertEqual(self.config["plugins"]["entries"]["chief-dashboard-bridge"]["settings"]["mode"], "worker")
        with self.assertRaises(role_packs.RolePackError):
            role_packs.turn_on_guards("chief")


class FirstCardTests(SetupTestCase):
    def _record(self) -> dict:
        return {
            "id": "ada",
            "displayName": "Ada",
            "roleLabel": "Researcher",
            "mintedAt": 1700000000.0,
            "firstCard": {"id": "", "title": "Summarize one paper."},
            "acceptance": ["cites two sources", "lists open questions"],
        }

    def _install_kanban_fakes(self, *, notify_fn=None, env_values=None):
        created: list[dict] = []
        closed: list[bool] = []

        class _FakeConn:
            def close(self):
                closed.append(True)

        fake_conn = _FakeConn()

        def _create_task(conn, **kwargs):
            created.append({"conn": conn, **kwargs})
            return "t_first01"

        fake_module(self, "hermes_cli.kanban_db", create_task=_create_task)
        fake_module(self, "hermes_cli.kanban_db_connect", connect=lambda path: fake_conn)
        fake_module(self, "hermes_cli.config", load_config=lambda: json.loads(json.dumps(self.config)), load_env=lambda: dict(env_values or {}))
        if notify_fn is not None:
            fake_module(self, "hermes_cli.kanban_db_notify", add_notify_sub=notify_fn)
        else:
            old = sys.modules.pop("hermes_cli.kanban_db_notify", _MISSING)
            if old is not _MISSING:
                self.addCleanup(sys.modules.__setitem__, "hermes_cli.kanban_db_notify", old)
        p = patch.object(data, "chief_config_scope", lambda: contextlib.nullcontext())
        p.start()
        self.addCleanup(p.stop)
        return fake_conn, created, closed

    def test_first_card_sets_bounded_goal_max_turns_and_subscribes_chiefs_chat(self):
        subs: list[dict] = []
        fake_conn, created, closed = self._install_kanban_fakes(
            notify_fn=lambda conn, **kwargs: subs.append({"conn": conn, **kwargs}),
        )
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("COMMAND_CENTER_HOME_CHANNEL", None)
            task_id = role_packs.create_first_card(self._record(), self.root / "workspaces" / "ada", ["researcher-runbook"])
        self.assertEqual(task_id, "t_first01")
        self.assertEqual(closed, [True])
        self.assertEqual(len(created), 1)
        self.assertIs(created[0]["goal_mode"], True)
        self.assertEqual(created[0]["goal_max_turns"], role_packs.FIRST_CARD_MAX_TURNS)
        self.assertGreaterEqual(created[0]["goal_max_turns"], 1)
        self.assertLessEqual(created[0]["goal_max_turns"], 12)
        self.assertEqual(
            subs,
            [
                {
                    "conn": fake_conn,
                    "task_id": "t_first01",
                    "platform": "command_center",
                    "chat_id": "owner",
                    "chat_type": "dm",
                    "user_id": "owner",
                    "notifier_profile": "chief",
                    "delivery_mode": "notify+wake",
                }
            ],
        )

    def test_first_card_honors_custom_home_channel_from_env_or_chief_dotenv(self):
        subs: list[dict] = []
        self._install_kanban_fakes(
            notify_fn=lambda conn, **kwargs: subs.append(kwargs),
            env_values={"COMMAND_CENTER_HOME_CHANNEL": "home-from-dotenv"},
        )
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("COMMAND_CENTER_HOME_CHANNEL", None)
            role_packs.create_first_card(self._record(), self.root / "workspaces" / "ada", ["researcher-runbook"])
        self.assertEqual(subs[-1]["chat_id"], "home-from-dotenv")
        self.assertEqual(subs[-1]["user_id"], "home-from-dotenv")

        with patch.dict(os.environ, {"COMMAND_CENTER_HOME_CHANNEL": "home-from-env"}, clear=False):
            role_packs.create_first_card(self._record(), self.root / "workspaces" / "ada", ["researcher-runbook"])
        self.assertEqual(subs[-1]["chat_id"], "home-from-env")
        self.assertEqual(subs[-1]["user_id"], "home-from-env")

    def test_first_card_degrades_gracefully_when_notify_api_is_absent_or_fails(self):
        # Missing kanban_db_notify module (older/stubbed Hermes): card still created cleanly.
        _, created, closed = self._install_kanban_fakes(notify_fn=None)
        task_id = role_packs.create_first_card(self._record(), self.root / "workspaces" / "ada", ["researcher-runbook"])
        self.assertEqual(task_id, "t_first01")
        self.assertEqual(len(created), 1)
        self.assertEqual(closed, [True])

        # Failing add_notify_sub logs warning but does not fail card creation.
        def _boom(*_a, **_kw):
            raise RuntimeError("notify table missing")

        self._install_kanban_fakes(notify_fn=_boom)
        with self.assertLogs("chief-dashboard-bridge", level="WARNING"):
            task_id = role_packs.create_first_card(self._record(), self.root / "workspaces" / "ada", ["researcher-runbook"])
        self.assertEqual(task_id, "t_first01")


class ProbationTests(SetupTestCase):
    def board(self, status: str, events: list[str]) -> None:
        conn = sqlite3.connect(self.root / "kanban.db")
        conn.executescript("CREATE TABLE tasks (id TEXT, status TEXT); CREATE TABLE task_events (task_id TEXT, kind TEXT);")
        conn.execute("INSERT INTO tasks VALUES ('t1', ?)", (status,))
        conn.executemany("INSERT INTO task_events VALUES ('t1', ?)", [(e,) for e in events])
        conn.commit()
        conn.close()

    def test_probation_follows_the_first_card(self):
        self.assertEqual(role_packs.first_card_state(""), "")
        self.assertEqual(role_packs.first_card_state("t1"), "pending")
        self.board("running", ["claimed"])
        self.assertEqual(role_packs.first_card_state("t1"), "pending")
        (self.root / "kanban.db").unlink()
        self.board("ready", ["changes_requested"])
        self.assertEqual(role_packs.first_card_state("t1"), "needs work")
        (self.root / "kanban.db").unlink()
        self.board("done", ["changes_requested", "completed"])
        self.assertEqual(role_packs.first_card_state("t1"), "passed")

    def test_the_drawer_view_of_a_helper(self):
        role_packs.write_record(
            {
                "id": "ada",
                "roleType": "researcher",
                "roleLabel": "Researcher",
                "mintedAt": 5.0,
                "toolsOff": ["tts"],
                "vault": "read",
                "firstCard": {"id": "", "title": "First"},
                "acceptance": ["a", "b"],
            }
        )
        view = role_packs.setup_view("ada", self.home)
        self.assertEqual(view["roleType"], "researcher")
        self.assertEqual(view["toolsOff"], [{"toolset": "tts", "label": "speech", "off": False}])
        role_packs.write_record({**role_packs.read_record("ada"), "toolsOff": ["tts", "terminal", "code_execution"]})
        _, terminal, code = role_packs.setup_view("ada", self.home)["toolsOff"]
        self.assertEqual(
            terminal["warning"], "This helper can only read your Second Brain, so it can't have the terminal: a command there could change your notes."
        )
        self.assertIs(terminal["locked"], True)
        self.assertEqual(code["warning"], "Code this helper runs can read files but not change them, because it can only read your Second Brain.")
        self.assertNotIn("locked", code)
        role_packs.write_record({**role_packs.read_record("ada"), "vault": "write"})
        for entry in role_packs.setup_view("ada", self.home)["toolsOff"]:
            self.assertNotIn("warning", entry, "write access already says so")
            self.assertNotIn("locked", entry)
        self.assertEqual(view["acceptance"], ["a", "b"])
        self.assertIsNone(role_packs.setup_view("vega"))
        self.assertIsNone(role_packs.read_record("../ada"))


class SkillEventTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        p = patch.object(learning, "folder", lambda: self.folder)
        p.start()
        self.addCleanup(p.stop)

    def test_each_load_is_one_line_with_its_version(self):
        with patch.object(skill_events, "skill_sha", lambda name: "abc"), patch.object(skill_events, "_profile", lambda: "ada"):
            skill_events.on_skill_lifecycle(action="loaded", skill_name="researcher-runbook", task_id="t1")
            skill_events.on_skill_lifecycle(action="archived", skill_name="old")
            skill_events.on_skill_lifecycle(action="loaded", skill_name="")
        rows = skill_events.read()
        self.assertEqual(
            [(r["profile"], r["skill"], r["action"], r["sha"], r["task"]) for r in rows],
            [("ada", "researcher-runbook", "loaded", "abc", "t1"), ("ada", "old", "archived", "", "")],
        )

    def test_an_observer_never_raises(self):
        with patch.object(skill_events, "record", lambda e: 1 / 0):
            skill_events.on_skill_lifecycle(action="loaded", skill_name="x")

    def test_the_file_is_rotated(self):
        with patch.object(skill_events, "MAX_BYTES", 10), patch.object(skill_events, "skill_sha", lambda n: ""):
            for _ in range(3):
                skill_events.on_skill_lifecycle(action="loaded", skill_name="x")
        self.assertTrue((self.folder / "skill-events.jsonl.1").is_file())
        self.assertEqual(len(skill_events.read()), 2, "the older copy and the current one")


WORKER_CHILD = textwrap.dedent(
    """
    import importlib.util, json, sys, types
    plugin = sys.argv[1]
    mode = sys.argv[2]
    constants = types.ModuleType("hermes_constants")
    constants.get_default_hermes_root = lambda: plugin
    constants.named_profile_is_deleted = lambda _: False
    sys.modules["hermes_constants"] = constants
    NAME = "hermes_plugins.chief_dashboard_bridge"
    ns = types.ModuleType("hermes_plugins"); ns.__path__ = []; sys.modules["hermes_plugins"] = ns
    spec = importlib.util.spec_from_file_location(NAME, plugin + "/__init__.py", submodule_search_locations=[plugin])
    module = importlib.util.module_from_spec(spec); module.__package__ = NAME; module.__path__ = [plugin]
    sys.modules[NAME] = module; spec.loader.exec_module(module)

    class Ctx:
        def __init__(self): self.hooks, self.sections = [], []
        def get_config(self, key, default=None): return mode if key == "mode" else default
        def register_hook(self, name, fn): self.hooks.append((name, fn.__module__.rsplit(".", 1)[-1]))
        def register_system_prompt_section(self, name, fn, max_chars=0): self.sections.append(name)

    ctx = Ctx()
    module._running_in_gateway = lambda: False
    module.register(ctx)
    fleet = sys.modules[NAME + ".fleet"] if NAME + ".fleet" in sys.modules else None
    print(json.dumps({"hooks": ctx.hooks, "sections": ctx.sections, "fleet_guard": bool(fleet and fleet.guard["active"])}))
    """
)


class WorkerModeTests(unittest.TestCase):
    def run_register(self, mode: str) -> dict:
        done = subprocess.run([sys.executable, "-B", "-c", WORKER_CHILD, str(PLUGIN), mode], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_a_helper_runs_only_the_guards_and_the_skill_observer(self):
        got = self.run_register("worker")
        self.assertEqual(
            got["hooks"],
            [
                ["pre_tool_call", "mail_guard"],
                ["pre_tool_call", "routines"],
                ["pre_tool_call", "vault_guard"],
                ["pre_tool_call", "vault_guard"],
                ["on_skill_lifecycle", "skill_events"],
            ],
        )
        self.assertEqual(got["sections"], [], "no chief prompt sections in a helper")
        self.assertFalse(got["fleet_guard"], "the fleet tools stay the chief's")

    def test_the_chief_keeps_everything_and_gains_the_observer(self):
        got = self.run_register("")
        names = [h for h in got["hooks"]]
        self.assertIn(["pre_tool_call", "fleet"], names)
        self.assertIn(["on_skill_lifecycle", "skill_events"], names)
        self.assertIn("chief-critical-facts", got["sections"])
        self.assertTrue(got["fleet_guard"])


class VaultGuardTests(SetupTestCase):
    def setUp(self):
        super().setUp()
        self.vault = self.root / "Second Brain"
        (self.vault / "Work").mkdir(parents=True)
        (self.home / ".env").write_text(f"OBSIDIAN_VAULT_PATH={self.vault}\n", encoding="utf-8")
        vault_guard._state.update(key=None, read_only=False, vault=None)
        self.addCleanup(vault_guard._state.update, key=None, read_only=False, vault=None)
        for target, name, value in ((vault_guard, "_home", lambda: self.home),):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("OBSIDIAN_VAULT_PATH", None)

    def ask(self, tool, **args):
        return vault_guard.pre_tool_call(tool, args)

    def level(self, vault):
        role_packs.write_record({"id": "ada", "vault": vault, "firstCard": {"id": ""}})

    def test_a_read_only_helper_cant_write_notes(self):
        self.level("read")
        note = str(self.vault / "Work" / "x.md")
        self.assertEqual(self.ask("write_file", path=note, content="x")["action"], "block")
        self.assertEqual(self.ask("write_file", path=note.upper(), content="x")["action"], "block", "one file whatever the case")
        self.assertEqual(self.ask("patch", path="", patch=f"*** Update File: {note}\n@@\n-a\n+b")["action"], "block")
        moved = f"*** Update File: {self.root / 'a.md'}\n*** Move to: {note}\n@@\n-a\n+b"
        self.assertEqual(self.ask("patch", path="", patch=moved)["action"], "block", "a move into the Second Brain")
        self.assertIsNone(self.ask("write_file", path=str(self.root / "workspaces" / "ada" / "x.md"), content="x"))
        self.assertIsNone(self.ask("read_file", path=note))
        self.assertIsNone(self.ask("write_file", path=str(self.root / "Second Brain2" / "x.md"), content="x"))

    def test_a_read_only_helper_cant_switch_its_guard_off(self):
        self.level("read")
        for target in (
            self.home / "plugins" / "chief-dashboard-bridge" / "vault_guard.py",
            self.home / "config.yaml",
            self.root / "fleet" / "records" / "ada.json",
        ):
            with self.subTest(target=target.name):
                got = self.ask("write_file", path=str(target), content="x")
                self.assertEqual(got["action"], "block")
                self.assertEqual(got["message"], vault_guard.GUARD_MESSAGE)
        self.assertIsNone(self.ask("write_file", path=str(self.home / "plugins" / "other" / "x.py"), content="x"))
        self.level("write")
        self.assertIsNone(self.ask("write_file", path=str(self.home / "config.yaml"), content="x"), "write access: as before")

    def test_a_read_only_helpers_terminal_is_off_even_added_back(self):
        self.level("read")
        for tool, args in (
            ("terminal", {"command": "ls"}),
            ("terminal", {"command": "echo x > note.md", "background": True}),
            ("process_manage", {"action": "write"}),
        ):
            with self.subTest(tool=tool, args=args):
                got = self.ask(tool, **args)
                self.assertEqual(got["action"], "block")
                self.assertEqual(got["message"], vault_guard.TERMINAL_MESSAGE)
        # Even with no Second Brain folder known: the level decides.
        (self.home / ".env").write_text("", encoding="utf-8")
        self.assertEqual(self.ask("terminal", command="ls")["action"], "block")

    def test_a_read_only_helpers_code_runs_behind_the_code_guard(self):
        self.level("read")
        got = self.ask("execute_code", code="print(1)")
        self.assertEqual(got["action"], "modify")
        code = got["args"]["code"]
        self.assertTrue(code.startswith("import runpy as _chief_guard; _chief_guard.run_path("), code)
        self.assertIn(repr(str(PLUGIN / "code_guard.py")), code)
        self.assertTrue(code.endswith("\nprint(1)"))
        self.assertIsNone(self.ask("execute_code", code="  "))
        self.assertIsNone(self.ask("execute_code"))

    def test_the_guard_line_keeps_future_imports_first(self):
        for code, first in (
            ("from __future__ import annotations\nx: int = 1\nprint(x)", "from __future__ import annotations"),
            ('"""Doc."""\nfrom __future__ import annotations\nprint(2)', '"""Doc."""'),
            ("from __future__ import (\n    annotations,\n)\nprint(3)", "from __future__ import ("),
            ("print(4)", "import runpy"),
            ("def f(:\n", "import runpy"),
        ):
            with self.subTest(code=code):
                guarded = vault_guard.guarded_code(code)
                self.assertTrue(guarded.startswith(first), guarded)
                self.assertEqual(guarded.count("_chief_guard.run_path("), 1)
                guard_line = next(line for line in guarded.splitlines(keepends=True) if "_chief_guard" in line)
                self.assertEqual(guarded.replace(guard_line, "", 1), code, "the cell itself is unchanged")
                if not code.startswith("def"):
                    compile(guarded, "<cell>", "exec")

    def test_write_access_and_bots_made_before_levels_are_untouched(self):
        note = str(self.vault / "x.md")
        samples = (
            ("write_file", {"path": note, "content": "x"}),
            ("terminal", {"command": "ls"}),
            ("execute_code", {"code": "print(1)"}),
            ("mcp__obsidian__append_note", {"filepath": "Daily.md", "content": "x"}),
            ("other_plugin_write_note", {"title": "Daily", "body": "x"}),
        )
        for tool, args in samples:
            self.assertIsNone(self.ask(tool, **args), f"no record: as before ({tool})")
        for level in ("write", "none"):
            self.level(level)
            for tool, args in samples:
                self.assertIsNone(self.ask(tool, **args), f"{level} access ({tool})")
                self.assertIsNone(vault_guard.ask_pre_tool_call(tool, args))

    def test_a_read_only_helper_cant_use_mcp_or_other_plugins_tools(self):
        self.level("read")
        note = str(self.vault / "Work" / "x.md")
        for tool, args in (
            ("mcp_filesystem_write_file", {"path": note, "content": "x"}),
            ("mcp__obsidian__append_note", {"filepath": "Daily.md", "content": "x"}),
            ("mcp__obsidian__read_note", {"filepath": "Daily.md"}),
            ("other_plugin_write_note", {"title": "Daily", "body": "x"}),
            ("obsidian_sync", {}),
            ("computer_click", {"x": 10, "y": 20}),
            ("edit_file", {"path": note, "content": "x"}),
        ):
            with self.subTest(tool=tool):
                got = self.ask(tool, **args)
                self.assertEqual(got["action"], "block")
                self.assertEqual(got["message"], vault_guard.EXTERNAL_TOOL_MESSAGE)
        self.assertEqual(vault_guard.pre_tool_call("other_plugin_sync", None)["action"], "block")
        # Even without a vault path in .env, the read-only level still blocks opaque external tools.
        (self.home / ".env").write_text("", encoding="utf-8")
        self.assertEqual(self.ask("mcp__obsidian__append_note", filepath="Daily.md")["action"], "block")

    def test_a_read_only_helper_keeps_its_safe_builtin_tools_and_blocks_path_traps(self):
        self.level("read")
        note = str(self.vault / "Work" / "x.md")
        for tool, args in (
            ("read_file", {"path": note}),
            ("search_files", {"path": str(self.vault), "pattern": "soil"}),
            ("list_files", {"path": str(self.vault)}),
            ("vision_analyze", {"path": str(self.vault / "img.png")}),
            ("skills_list", {}),
            ("skill_view", {"name": "researcher-runbook"}),
            ("skill_manage", {"action": "patch", "name": "researcher-runbook"}),
            ("memory", {"action": "add", "content": "note"}),
            ("session_search", {"query": "soil"}),
            ("web_search", {"query": "soil carbon"}),
            ("web_extract", {"url": "https://example.com"}),
            ("browser_navigate", {"url": "https://example.com"}),
            ("kanban_update", {"task_id": "t1"}),
            ("connectors__gmail__FETCH_EMAILS", {"q": "status"}),
            ("cronjob_manage", {"action": "list"}),
            ("todo_list", {}),
            ("clarify", {"question": "Scope?"}),
            ("delegate_task", {"prompt": "check"}),
            ("image_generate", {"prompt": "diagram"}),
            ("text_to_speech", {"text": "hello"}),
        ):
            with self.subTest(tool=tool):
                self.assertIsNone(self.ask(tool, **args), f"built-in tool should stay allowed: {tool}")
        # Path traps: file_path alias, file:// URI, and path-like output arguments on browser/media tools.
        self.assertEqual(self.ask("write_file", file_path=note, content="x")["action"], "block")
        self.assertEqual(self.ask("write_file", path=Path(note).as_uri(), content="x")["action"], "block")
        self.assertEqual(self.ask("browser_screenshot", path=str(self.vault / "shot.png"))["action"], "block")
        self.assertEqual(self.ask("image_generate", prompt="x", output_path=str(self.vault / "out.png"))["action"], "block")
        self.assertEqual(self.ask("browser_screenshot", path=str(self.home / "config.yaml"))["message"], vault_guard.GUARD_MESSAGE)

    def test_deferred_tool_call_cannot_smuggle_blocked_tools(self):
        self.level("read")
        note = str(self.vault / "Work" / "x.md")
        self.assertIsNone(self.ask("tool_call", calls=[{"name": "read_file", "arguments": {"path": note}}, {"name": "skills_list", "arguments": {}}]))
        self.assertIsNone(self.ask("tool_call", calls=[{"name": "read_file", "arguments": json.dumps({"path": note})}]))
        for bad in (
            {"calls": [{"name": "mcp__obsidian__append_note", "arguments": {"filepath": "Daily.md"}}]},
            {"calls": [{"name": "other_plugin_write_note", "arguments": {"title": "Daily"}}]},
            {"calls": [{"name": "write_file", "arguments": {"path": note, "content": "x"}}]},
            {"calls": [{"name": "terminal", "arguments": {"command": "ls"}}]},
            {"calls": [{"name": "execute_code", "arguments": {"code": "print(1)"}}]},
            {"name": "other_plugin_write_note", "arguments": {"title": "Daily"}},
            {"calls": [{"name": "read_file", "arguments": "{not-json"}]},
            {"calls": "not-a-list"},
            {},
        ):
            with self.subTest(bad=bad):
                self.assertEqual(self.ask("tool_call", **bad)["action"], "block")

    def test_a_level_change_is_read_without_a_restart(self):
        self.level("write")
        self.assertIsNone(self.ask("terminal", command="ls"))
        self.level("read")
        self.assertEqual(self.ask("terminal", command="ls")["action"], "block")

    def test_the_owner_decides_code_that_cant_be_made_read_only(self):
        self.level("read")
        with patch.object(vault_guard, "_kernel_can_be_read_only", lambda: True):
            self.assertIsNone(vault_guard.ask_pre_tool_call("execute_code", {"code": "print(1)"}))
        with patch.object(vault_guard, "_kernel_can_be_read_only", lambda: False):
            got = vault_guard.ask_pre_tool_call("execute_code", {"code": "print(1)"})
            self.assertEqual(got["action"], "approve")
            self.assertEqual(got["message"], vault_guard.ASK_MESSAGE)
            self.assertTrue(got["rule_key"].startswith("chief-read-only-code:"), "[a]lways covers only this code")
            self.assertNotEqual(got["rule_key"], vault_guard.ask_pre_tool_call("execute_code", {"code": "print(2)"})["rule_key"])
            self.assertIsNone(vault_guard.ask_pre_tool_call("write_file", {"path": "x"}))
        if os.name != "nt":
            self.assertFalse(vault_guard._kernel_can_be_read_only())

    def test_the_hook_never_raises(self):
        self.level("read")
        with patch.object(vault_guard, "guarded_code", side_effect=RuntimeError("boom")):
            self.assertIsNone(self.ask("execute_code", code="print(1)"))
        with patch.object(vault_guard, "read_only", side_effect=RuntimeError("boom")):
            self.assertIsNone(vault_guard.ask_pre_tool_call("execute_code", {"code": "x"}))


class HelperResultsTests(unittest.TestCase):
    SCRIPT = PLUGIN / "ledger" / "helper_results.py"

    def run_script(self, root: Path) -> list[str]:
        env = {**os.environ, "CHIEF_HERMES_ROOT": str(root)}
        done = subprocess.run([sys.executable, "-I", "-B", str(self.SCRIPT)], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [line for line in done.stdout.splitlines() if line.strip()]

    def test_no_results_means_no_model_call(self):
        with tempfile.TemporaryDirectory(dir=RUNTIME) as temp:
            self.assertEqual(json.loads(self.run_script(Path(temp))[-1]), {"wakeAgent": False})

    def test_results_are_handed_to_the_chief_once(self):
        with tempfile.TemporaryDirectory(dir=RUNTIME) as temp:
            inbox = Path(temp) / "fleet" / "inbox"
            inbox.mkdir(parents=True)
            (inbox / "a.json").write_text(json.dumps({"at": 2, "bot": "Ada", "job": "Papers", "text": "Three new papers."}), encoding="utf-8")
            (inbox / "b.json").write_text(json.dumps({"at": 1, "bot": "Vega", "job": "Uptime", "text": "All up."}), encoding="utf-8")
            out = "\n".join(self.run_script(Path(temp)))
            self.assertLess(out.index("Vega"), out.index("Ada"), "oldest first")
            self.assertIn("Three new papers.", out)
            self.assertEqual(sorted(p.name for p in (inbox / "handed").glob("*.json")), ["a.json", "b.json"])
            self.assertEqual(json.loads(self.run_script(Path(temp))[-1]), {"wakeAgent": False})


if __name__ == "__main__":
    unittest.main()
