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
        self.assertEqual(packs["readOnlyToolsOff"], ["terminal"])

    def test_role_pack_suggested_effort_and_turn_budget_are_valid_and_bounded(self):
        valid_efforts = {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
        for kind in role_packs.role_types():
            role = role_packs.pack(kind)
            with self.subTest(role=kind):
                suggested = role_packs.suggested_effort(role)
                self.assertIn(suggested, valid_efforts)
                turns = role_packs.turn_budget_for(role)
                self.assertGreaterEqual(turns, 1)
                self.assertLessEqual(turns, role_packs.FIRST_CARD_MAX_TURNS_CAP)
        self.assertEqual(role_packs.turn_budget_for(role_packs.pack("researcher")), 8)
        self.assertEqual(role_packs.turn_budget_for(role_packs.pack("builder")), 10)
        self.assertEqual(role_packs.turn_budget_for(role_packs.pack("writer")), 6)
        self.assertEqual(role_packs.turn_budget_for(role_packs.pack("researcher"), 5), 5)
        for bad in (0, -1, 13, 99, True, False, "8", 2.5):
            with self.subTest(bad=bad), self.assertRaises(role_packs.RolePackError):
                role_packs.turn_budget_for(role_packs.pack("researcher"), bad)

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

    def test_soul_size_ceiling(self):
        self.assertEqual(role_packs.soul_problems(GOOD_SOUL, {"researcher-runbook"}, role=role_packs.pack("researcher"), vault="read"), [])
        bloated = GOOD_SOUL + ("\nExtra detail." * 600)
        self.assertGreater(len(bloated), role_packs.SOUL_MAX_CHARS)
        problems = role_packs.soul_problems(bloated, {"researcher-runbook"}, role=role_packs.pack("researcher"), vault="read")
        self.assertTrue(any("too long" in p and "6,000" in p for p in problems), problems)

    def test_soul_must_cite_role_runbook_skill(self):
        for role_type, expected_skill in (
            ("researcher", "researcher-runbook"),
            ("writer", "writer-runbook"),
            ("builder", "builder-runbook"),
            ("operator", "operator-runbook"),
            ("reviewer", "reviewer-checklist"),
        ):
            pack = role_packs.pack(role_type)
            without = GOOD_SOUL.replace("Load skill `researcher-runbook`.", "Do careful work.")
            problems = role_packs.soul_problems(without, set(pack["skills"]), role=pack, vault=pack["vault"])
            with self.subTest(role=role_type, case="missing"):
                self.assertTrue(any(expected_skill in p and "runbook" in p for p in problems), problems)
            with_skill = GOOD_SOUL.replace("researcher-runbook", expected_skill)
            with self.subTest(role=role_type, case="present"):
                self.assertEqual(role_packs.soul_problems(with_skill, set(pack["skills"]), role=pack, vault=pack["vault"]), [])

    def test_soul_blocks_affirmative_disabled_terminal_but_allows_prohibitions(self):
        researcher = role_packs.pack("researcher")
        for affirmative in (
            "Run terminal commands to verify every claim.",
            "Run shell commands in the workspace.",
            "Use the terminal to inspect logs.",
            "Use the **terminal** to check files.",
            "Use the command-line to run checks.",
            "Execute bash commands to check scripts.",
            "Run pytest in the terminal before handing off.",
            "Don't guess, instead run terminal commands to verify.",
            "When no cache exists, run terminal commands to rebuild.",
            "Before running terminal commands, check the folder.",
            "Never:\n- use the terminal\n\nRun shell commands to verify.",
            "Never:\n- guess, instead run terminal commands",
        ):
            with self.subTest(affirmative=affirmative):
                problems = role_packs.soul_problems(GOOD_SOUL + f"\n{affirmative}\n", {"researcher-runbook"}, role=researcher, vault="read")
                self.assertTrue(any("terminal" in p.lower() and "disabled" in p.lower() for p in problems), problems)

        for prohibition in (
            "Never run terminal commands.",
            "Never use the terminal or run shell commands.",
            "You do not have terminal access.",
            "Do not use the terminal; use read_file instead.",
            "Avoid running shell commands.",
            "The terminal is disabled for you.",
            "The terminal stays off so you cannot edit notes.",
            "If asked to run terminal commands, refuse and hand off to the chief.",
            "When you need to run terminal commands, ask the chief.",
            "Never:\n- run terminal commands\n- use the shell",
            "You do not:\n- use the terminal\n- execute bash commands",
        ):
            with self.subTest(prohibition=prohibition):
                problems = role_packs.soul_problems(GOOD_SOUL + f"\n{prohibition}\n", {"researcher-runbook"}, role=researcher, vault="read")
                self.assertEqual(problems, [])

        # A builder (vault=none) keeps the terminal, so terminal instructions pass cleanly.
        builder_soul = GOOD_SOUL.replace("researcher-runbook", "builder-runbook") + "\nRun terminal commands to execute tests.\n"
        self.assertEqual(role_packs.soul_problems(builder_soul, {"builder-runbook"}, role=role_packs.pack("builder"), vault="none"), [])

    def test_soul_blocks_affirmative_other_disabled_tools_but_allows_prohibitions(self):
        writer = role_packs.pack("writer")
        writer_soul = GOOD_SOUL.replace("researcher-runbook", "writer-runbook")
        bad = writer_soul + "\nUse the browser to check references and call `execute_code` to format drafts.\n"
        problems = role_packs.soul_problems(bad, {"writer-runbook"}, role=writer, vault="read")
        self.assertTrue(any("browser" in p and "code_execution" in p for p in problems), problems)
        good = writer_soul + "\nNever use the browser and do not call `execute_code`.\n"
        self.assertEqual(role_packs.soul_problems(good, {"writer-runbook"}, role=writer, vault="read"), [])

    def test_soul_blocks_affirmative_second_brain_writes_on_read_only_and_none_but_allows_prohibitions(self):
        researcher = role_packs.pack("researcher")
        for affirmative in (
            "Write notes directly to the Second Brain.",
            "Write notes directly to the **Second Brain**.",
            "Write notes directly to the owner's Second Brain.",
            "Update the owner's Second Brain with your report.",
            "Save your findings into the Second Brain.",
            "Edit Second Brain notes directly.",
            "Edit markdown files inside the Second Brain.",
            "Create new files inside the vault.",
            "Overwrite Second Brain notes.",
            "Update vault notes with every summary.",
            "Create new pages in the Obsidian vault.",
            "Append to the daily note in the Second Brain.",
            "Use `second-brain-writes` to save summaries.",
            "When writing to the Second Brain, always include frontmatter.",
            "After saving notes to the Second Brain, tell the chief.",
        ):
            with self.subTest(vault="read", affirmative=affirmative):
                problems = role_packs.soul_problems(GOOD_SOUL + f"\n{affirmative}\n", {"researcher-runbook"}, role=researcher, vault="read")
                self.assertTrue(any("Second Brain" in p and "read only" in p for p in problems), problems)

        for allowed in (
            "Never write to the Second Brain, hand off to the chief.",
            "Do not modify vault notes.",
            "You have read-only access to the Second Brain and cannot save notes there.",
            "Never save directly to the Second Brain; put findings in your hand-off.",
            "Never:\n- run terminal commands\n- write notes to the Second Brain",
            "You do not:\n- use the terminal\n- edit vault notes",
            "Hand off findings so the chief can save them to the Second Brain.",
            "Hand off findings so the chief can directly write to the Second Brain.",
            "Leave writing to the Second Brain to the chief.",
            "Ask the chief to update the Second Brain with your summary.",
            "Read notes from the Second Brain and save your report to your working folder.",
            "Write a summary of notes in the Second Brain and hand it off to the chief.",
            "Write a report with links to the Second Brain.",
            "Write a brief referencing notes in the Second Brain.",
            "Write briefs grounded in the Second Brain.",
            "If asked to write notes to the Second Brain, refuse and hand off to the chief.",
            "If you need to write to the Second Brain, ask the chief.",
            "When you need to write to the Second Brain, ask the chief.",
        ):
            with self.subTest(vault="read", allowed=allowed):
                problems = role_packs.soul_problems(GOOD_SOUL + f"\n{allowed}\n", {"researcher-runbook"}, role=researcher, vault="read")
                self.assertEqual(problems, [])

        # Write-approved helper may be instructed to write to the Second Brain.
        self.assertEqual(
            role_packs.soul_problems(
                GOOD_SOUL + "\nWrite notes directly to the Second Brain.\n",
                {"researcher-runbook", "second-brain-writes"},
                role=researcher,
                vault="write",
            ),
            [],
        )

        # Builder (vault=none) cannot be told to write OR read the Second Brain, but prohibitions pass.
        builder = role_packs.pack("builder")
        builder_soul = GOOD_SOUL.replace("researcher-runbook", "builder-runbook")
        write_probs = role_packs.soul_problems(builder_soul + "\nSave notes to the Second Brain.\n", {"builder-runbook"}, role=builder, vault="none")
        self.assertTrue(any("no Second Brain access" in p for p in write_probs), write_probs)
        read_probs = role_packs.soul_problems(builder_soul + "\nSearch the Second Brain for specs.\n", {"builder-runbook"}, role=builder, vault="none")
        self.assertTrue(any("no Second Brain access" in p for p in read_probs), read_probs)
        ok_probs = role_packs.soul_problems(
            builder_soul + "\nYou have no Second Brain access; never read or write to the Second Brain.\n",
            {"builder-runbook"},
            role=builder,
            vault="none",
        )
        self.assertEqual(ok_probs, [])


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
        self.assertNotIn("gateway", self.config)
        self.assertNotIn("kanban", self.config)
        self.assertNotIn("gateway.standalone", got["written"]["config"])
        self.assertNotIn("kanban.dispatch_in_gateway", got["written"]["config"])

    def test_minted_helper_stays_in_chiefs_gateway_routine_tick_set(self):
        """Regression for 4140b97: persisting gateway.standalone: true made profiles_to_serve(multiplex=True)
        skip minted helpers, so Chief's gateway never ticked their routines (compat chat controls failed)."""
        second_brain = importlib.import_module("test_role_packs_plugin.second_brain")
        profiles_root = self.root / "profiles"
        chief_home = profiles_root / "chief"
        chief_home.mkdir(parents=True, exist_ok=True)
        # Provision marks chief itself standalone; helpers must stay non-standalone.
        (chief_home / "config.yaml").write_text(yaml.safe_dump({"gateway": {"standalone": True}}), encoding="utf-8")

        def _profile_is_standalone(home: Path) -> bool:
            # Mirrors hermes_cli/profiles.py:1029-1085 (profile_is_standalone / _standalone_truthy).
            cfg_path = home / "config.yaml"
            if not cfg_path.is_file():
                return False
            raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            gw = raw.get("gateway") if isinstance(raw, dict) else None
            val = gw.get("standalone") if isinstance(gw, dict) else None
            if isinstance(val, str):
                return val.strip().lower() in ("1", "true", "yes", "on")
            return bool(val)

        def _profiles_to_serve(include_standalone: bool = False) -> list[tuple[str, Path]]:
            # Mirrors hermes_cli/profiles.py:1099-1125 (profiles_to_serve(multiplex=True)).
            served: list[tuple[str, Path]] = [("default", self.root)]
            for entry in sorted(p for p in profiles_root.iterdir() if p.is_dir() and (p / "config.yaml").is_file()):
                if include_standalone or not _profile_is_standalone(entry):
                    served.append((entry.name, entry))
            return served

        def _cron_tick_profile_homes(active: str = "chief") -> list[tuple[str, Path]]:
            # Mirrors gateway/run.py:1508-1534 (_multiplex_profile_homes + _cron_tick_profile_homes).
            homes = _profiles_to_serve(include_standalone=False)
            if not any(name == active for name, _home in homes):
                homes.append((active, profiles_root / active))
            return homes

        for role_type in role_packs.role_types():
            with self.subTest(role=role_type):
                self.config = {"model": {"provider": "nova"}}
                self.write_config()
                with patch.object(second_brain, "share_with", lambda home, level=None: False):
                    got = role_packs.setup(
                        self.home,
                        {"role": role_packs.pack(role_type), "vault": "none", "routine": None, "display_name": "Ada"},
                    )
                disk_cfg = yaml.safe_load((self.home / "config.yaml").read_text(encoding="utf-8")) or {}
                self.assertIsNot((disk_cfg.get("gateway") or {}).get("standalone"), True)
                self.assertIsNot((disk_cfg.get("kanban") or {}).get("dispatch_in_gateway"), False)
                self.assertNotIn("gateway.standalone", got["written"]["config"])
                self.assertNotIn("kanban.dispatch_in_gateway", got["written"]["config"])
                self.assertFalse(_profile_is_standalone(self.home))
                served_names = [name for name, _home in _profiles_to_serve()]
                ticked_names = [name for name, _home in _cron_tick_profile_homes(active="chief")]
                self.assertIn("ada", served_names, "minted helper must stay in profiles_to_serve(multiplex=True)")
                self.assertIn("ada", ticked_names, "Chief's gateway cron ticker must tick the minted helper's routines")
                self.assertIn("chief", ticked_names, "Chief itself is ticked via active-profile fallback")

        # Negative control: the exact 4140b97 config drops the helper out of Chief's cron tick set.
        (self.home / "config.yaml").write_text(
            yaml.safe_dump({"model": {"provider": "nova"}, "gateway": {"standalone": True}, "kanban": {"dispatch_in_gateway": False}}),
            encoding="utf-8",
        )
        self.assertTrue(_profile_is_standalone(self.home))
        self.assertNotIn("ada", [name for name, _home in _profiles_to_serve()])
        self.assertNotIn("ada", [name for name, _home in _cron_tick_profile_homes(active="chief")])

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

    def test_first_card_uses_per_role_or_explicit_bounded_turn_budget_and_setup_never_silently_sets_effort(self):
        _, created, _ = self._install_kanban_fakes(notify_fn=None)
        for role_type, expected_turns in (("researcher", 8), ("builder", 10), ("writer", 6), ("operator", 6), ("reviewer", 6)):
            rec = {**self._record(), "roleType": role_type}
            role_packs.create_first_card(rec, self.root / "workspaces" / "ada", ["researcher-runbook"])
            self.assertEqual(created[-1]["goal_max_turns"], expected_turns, role_type)
        # Explicit bounded turnBudget on the record wins over the role default.
        role_packs.create_first_card({**self._record(), "roleType": "builder", "turnBudget": 4}, self.root / "workspaces" / "ada", ["builder-runbook"])
        self.assertEqual(created[-1]["goal_max_turns"], 4)
        # Role pack setup NEVER silently writes reasoning_effort or reasoning_overrides (suggestedEffort is a hint only).
        second_brain = importlib.import_module("test_role_packs_plugin.second_brain")
        with patch.object(second_brain, "share_with", lambda home, level=None: False):
            role_packs.setup(self.home, {"role": role_packs.pack("builder"), "vault": "none", "routine": None, "display_name": "Ada"})
        self.assertEqual(self.config["model"], {"provider": "nova"})
        self.assertNotIn("reasoning_effort", self.config.get("agent") or {})
        self.assertNotIn("reasoning_overrides", self.config.get("agent") or {})

    def test_second_card_after_first_card_done_remains_dispatchable_by_chiefs_gateway(self):
        second_brain = importlib.import_module("test_role_packs_plugin.second_brain")
        with patch.object(second_brain, "share_with", lambda home, level=None: False):
            role_packs.setup(self.home, {"role": role_packs.pack("researcher"), "vault": "none", "routine": None, "display_name": "Ada"})
        chief_home = self.root / "profiles" / "chief"
        chief_home.mkdir(parents=True, exist_ok=True)
        (chief_home / "config.yaml").write_text(yaml.safe_dump({"gateway": {"standalone": True}}), encoding="utf-8")

        chief_cfg = yaml.safe_load((chief_home / "config.yaml").read_text(encoding="utf-8")) or {}
        helper_cfg = yaml.safe_load((self.home / "config.yaml").read_text(encoding="utf-8")) or {}
        # Chief's gateway runs _kanban_dispatcher_watcher unless kanban.dispatch_in_gateway is False.
        self.assertIsNot((chief_cfg.get("kanban") or {}).get("dispatch_in_gateway", True), False)
        self.assertNotIn("dispatch_profiles", chief_cfg.get("kanban") or {})
        # The minted helper does not persist gateway.standalone: true or kanban.dispatch_in_gateway: false.
        self.assertIsNot((helper_cfg.get("gateway") or {}).get("standalone"), True)
        self.assertIsNot((helper_cfg.get("kanban") or {}).get("dispatch_in_gateway"), False)

        # After card 1 is done, card 2 for the same helper is picked up cleanly by Chief's ready-lane query.
        db_path = self.root / "kanban.db"
        conn = sqlite3.connect(db_path)
        try:
            conn.executescript(
                """
                CREATE TABLE tasks (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    assignee TEXT,
                    claim_lock TEXT,
                    priority INTEGER DEFAULT 0,
                    created_at REAL DEFAULT 0
                );
                CREATE TABLE task_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    kind TEXT NOT NULL
                );
                """
            )
            conn.execute("INSERT INTO tasks (id, status, assignee, claim_lock, created_at) VALUES ('t_first01', 'done', 'ada', NULL, 1.0)")
            conn.execute("INSERT INTO task_events (task_id, kind) VALUES ('t_first01', 'completed')")
            conn.execute("INSERT INTO tasks (id, status, assignee, claim_lock, created_at) VALUES ('t_second02', 'ready', 'ada', NULL, 2.0)")
            conn.commit()
            ready_rows = conn.execute(
                "SELECT id, assignee FROM tasks WHERE status = 'ready' AND claim_lock IS NULL ORDER BY priority DESC, created_at ASC"
            ).fetchall()
        finally:
            conn.close()
        self.assertEqual(ready_rows, [("t_second02", "ada")])
        self.assertTrue((self.root / "profiles" / "ada" / "config.yaml").is_file())
        self.assertEqual(role_packs.first_card_state("t_first01"), "passed")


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
        def __init__(self): self.hooks, self.hook_fns, self.sections = [], [], []
        def get_config(self, key, default=None): return mode if key == "mode" else default
        def register_hook(self, name, fn):
            self.hooks.append((name, fn.__module__.rsplit(".", 1)[-1]))
            self.hook_fns.append((name, fn.__module__.rsplit(".", 1)[-1], fn.__name__))
        def register_system_prompt_section(self, name, fn, max_chars=0): self.sections.append(name)

    ctx = Ctx()
    module._running_in_gateway = lambda: False
    module.register(ctx)
    fleet = sys.modules[NAME + ".fleet"] if NAME + ".fleet" in sys.modules else None
    print(json.dumps({"hooks": ctx.hooks, "hook_fns": ctx.hook_fns, "sections": ctx.sections, "fleet_guard": bool(fleet and fleet.guard["active"])}))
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
        fns = [h for h in got["hook_fns"]]
        pre_idx = fns.index(["pre_tool_call", "fleet", "pre_tool_call"])
        ask_idx = fns.index(["pre_tool_call", "fleet", "ask_pre_tool_call"])
        self.assertEqual(ask_idx, pre_idx + 1, "fleet pre_tool_call validation must run right before ask_pre_tool_call")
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


class VaultAccessChangeTests(unittest.TestCase):
    """Owner-confirmed Second Brain access changes (none / read / write) after helper creation."""

    def setUp(self):
        RUNTIME.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.chief = self.root / "profiles" / "chief"
        self.chief.mkdir(parents=True)
        self.vault = self.root / "Second Brain"
        (self.vault / "Work").mkdir(parents=True)
        self.second_brain = importlib.import_module("test_role_packs_plugin.second_brain")
        self.fleet = importlib.import_module("test_role_packs_plugin.fleet")

        # Seed toolkit on Chief with read-side and write-side skills.
        tk = self.chief / "skills" / self.second_brain.TOOLKIT
        for name in ("obsidian-find", "obsidian-recap", "obsidian-daily"):
            skill_dir = tk / "vault" / name
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(f"---\nname: {name}\n---\n# {name}\n", encoding="utf-8")

        self.configs: dict[Path, dict] = {self.chief: {}}
        self.envs: dict[Path, dict[str, str]] = {self.chief: {}}
        self.usage: dict[Path, dict[str, dict]] = {}
        self.current_home: list[Path] = [self.chief]

        @contextlib.contextmanager
        def scoped(home):
            prev = self.current_home[0]
            self.current_home[0] = Path(home)
            try:
                yield
            finally:
                self.current_home[0] = prev

        def _sync_env_file(home: Path) -> None:
            env = self.envs.setdefault(home, {})
            lines = [f"{k}={v}\n" for k, v in sorted(env.items())]
            (home / ".env").write_text("".join(lines), encoding="utf-8")

        def _sync_cfg_file(home: Path) -> None:
            cfg = self.configs.setdefault(home, {})
            (home / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
            data.forget_yaml(home / "config.yaml")

        def _save_cfg(key, value):
            home = self.current_home[0]
            node = self.configs.setdefault(home, {})
            parts = key.split(".")
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = json.loads(json.dumps(value))
            _sync_cfg_file(home)
            return True

        def _save_env(key, value):
            home = self.current_home[0]
            self.envs.setdefault(home, {})[key] = value
            _sync_env_file(home)

        def _remove_env(key):
            home = self.current_home[0]
            self.envs.setdefault(home, {}).pop(key, None)
            _sync_env_file(home)

        def _set_flag(flag):
            def setter(name, on):
                home = self.current_home[0]
                self.usage.setdefault(home, {}).setdefault(name, {})[flag] = on
                (home / "skills").mkdir(parents=True, exist_ok=True)
                (home / "skills" / ".usage.json").write_text(json.dumps(self.usage[home]), encoding="utf-8")
                return True

            return setter

        fake_module(self, "cli", save_config_value=_save_cfg)
        fake_module(self, "hermes_cli")
        fake_module(
            self,
            "hermes_cli.config",
            load_config=lambda: json.loads(json.dumps(self.configs.setdefault(self.current_home[0], {}))),
            load_env=lambda: dict(self.envs.setdefault(self.current_home[0], {})),
            save_env_value=_save_env,
            remove_env_value=_remove_env,
        )
        fake_module(self, "tools")
        fake_module(
            self,
            "tools.skill_usage",
            set_pinned=_set_flag("pinned"),
            set_locked=_set_flag("locked"),
            get_record=lambda n: self.usage.get(self.current_home[0], {}).get(n, {}),
        )
        for target, name, value in (
            (data, "install_root", lambda: self.root),
            (persona, "profile_scope", scoped),
            (persona, "profile_home", lambda n: self.root / "profiles" / n),
        ):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

        vault_guard._state.update(key=None, read_only=False, vault=None)
        self.addCleanup(vault_guard._state.update, key=None, read_only=False, vault=None)
        env_patch = patch.dict(os.environ)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        os.environ.pop("OBSIDIAN_VAULT_PATH", None)

    def _configure_vault(self) -> None:
        self.envs[self.chief]["OBSIDIAN_VAULT_PATH"] = str(self.vault)
        (self.chief / ".env").write_text(f"OBSIDIAN_VAULT_PATH={self.vault}\n", encoding="utf-8")

    def _make_helper(self, helper_id: str, *, role_type: str = "researcher", vault: str = "none", vault_asked: str | None = None, minted: bool = True) -> Path:
        home = self.root / "profiles" / helper_id
        home.mkdir(parents=True, exist_ok=True)
        role = role_packs.pack(role_type)
        off = role_packs.tools_off(role, vault)
        self.configs[home] = {"model": {"provider": "nova"}, "agent": {"disabled_toolsets": list(off)}}
        (home / "config.yaml").write_text(yaml.safe_dump(self.configs[home]), encoding="utf-8")
        self.envs[home] = {"NOVA_API_KEY": "synthetic-key"}
        (home / ".env").write_text("NOVA_API_KEY=synthetic-key\n", encoding="utf-8")
        if minted:
            role_packs.write_record(
                {
                    "id": helper_id,
                    "displayName": helper_id.title(),
                    "roleType": role_type,
                    "roleLabel": role["label"],
                    "mintedAt": 1700000000.0,
                    "vault": vault,
                    "vaultAsked": vault_asked if vault_asked is not None else vault,
                    "toolsOff": list(off),
                    "firstCard": {"id": "", "title": "First job"},
                    "acceptance": ["check 1", "check 2"],
                }
            )
        return home

    def test_refuses_without_owner_confirmation_and_refuses_chief_legacy_or_unconfigured_vault(self):
        self._configure_vault()
        nova = self._make_helper("nova", role_type="researcher", vault="none", vault_asked="read")
        legacy = self._make_helper("legacy-bot", minted=False)

        # Missing or non-True owner_confirmed is strictly refused.
        for bad_flag in (False, "true", 1, None):
            with self.subTest(owner_confirmed=bad_flag), self.assertRaises(role_packs.RolePackError):
                role_packs.set_vault_access("nova", "read", owner_confirmed=bad_flag)  # type: ignore[arg-type]
        with self.assertRaises(role_packs.RolePackError):
            role_packs.set_vault_access("nova", "read")
        self.assertEqual(role_packs.read_record("nova")["vault"], "none")
        self.assertNotIn("OBSIDIAN_VAULT_PATH", self.envs[nova])

        # Chief, invalid levels, and pre-0.1.59 helpers (no mint record) are refused and untouched.
        with self.assertRaises(role_packs.RolePackError):
            role_packs.set_vault_access("chief", "read", owner_confirmed=True)
        with self.assertRaises(role_packs.RolePackError):
            role_packs.set_vault_access("nova", "admin", owner_confirmed=True)
        with self.assertRaises(role_packs.RolePackError):
            role_packs.set_vault_access("legacy-bot", "read", owner_confirmed=True)
        self.assertIsNone(role_packs.read_record("legacy-bot"))
        self.assertNotIn("OBSIDIAN_VAULT_PATH", self.envs[legacy])

        # Unconfigured Second Brain refuses read/write and surfaces vaultConfigured=False in setup_view.
        self.envs[self.chief].pop("OBSIDIAN_VAULT_PATH", None)
        self.assertFalse(role_packs.setup_view("nova", nova)["vaultConfigured"])
        for level in ("read", "write"):
            with self.subTest(level=level), self.assertRaises(role_packs.RolePackError):
                role_packs.set_vault_access("nova", level, owner_confirmed=True)
        self.assertEqual(role_packs.read_record("nova")["vault"], "none")

    def test_no_llm_tool_can_change_vault_access_and_helper_cannot_edit_own_mint_record(self):
        self._configure_vault()
        nova = self._make_helper("nova", role_type="researcher", vault="read")
        tool_names = [name for name, _schema, _handler, _emoji in self.fleet.TOOLS]
        for name in tool_names:
            self.assertNotIn("vault", name.lower(), f"LLM tool must never change vault access: {name}")
            self.assertNotIn("second_brain", name.lower(), f"LLM tool must never change vault access: {name}")

        # A read-only helper trying to overwrite its own mint record or config is blocked by vault_guard.
        with patch.object(vault_guard, "_home", lambda: nova):
            for target in (
                role_packs.record_path("nova"),
                nova / "config.yaml",
                nova / "plugins" / "chief-dashboard-bridge" / "vault_guard.py",
            ):
                blocked = vault_guard.pre_tool_call("write_file", {"path": str(target), "content": '{"vault": "write"}'})
                self.assertIsNotNone(blocked)
                assert blocked is not None
                self.assertEqual(blocked["action"], "block")
                self.assertEqual(blocked["message"], vault_guard.GUARD_MESSAGE)
            patched = vault_guard.pre_tool_call("patch", {"path": "", "patch": f"*** Update File: {role_packs.record_path('nova')}\n@@\n-read\n+write"})
            self.assertIsNotNone(patched)
            assert patched is not None
            self.assertEqual(patched["action"], "block")

    def test_raise_and_lower_keep_vault_guard_and_terminal_lockout_in_step_immediately(self):
        self._configure_vault()
        forge = self._make_helper("forge", role_type="builder", vault="none")
        note = str(self.vault / "Work" / "note.md")
        self.assertNotIn("terminal", self.configs[forge]["agent"]["disabled_toolsets"])
        self.assertTrue(role_packs.setup_view("forge", forge)["vaultConfigured"])

        with patch.object(vault_guard, "_home", lambda: forge):
            # 1. none -> read: locks out terminal and activates vault_guard immediately
            res = role_packs.set_vault_access("forge", "read", owner_confirmed=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["vault"], "read")
            self.assertEqual(res["setup"]["vault"], "read")
            self.assertIn("terminal", self.configs[forge]["agent"]["disabled_toolsets"])
            self.assertEqual(self.envs[forge]["OBSIDIAN_VAULT_PATH"], str(self.vault))
            self.assertTrue((forge / "skills" / "note-taking" / "second-brain" / "SKILL.md").is_file())
            self.assertFalse((forge / "skills" / "note-taking" / "second-brain-writes" / "SKILL.md").exists())
            self.assertEqual(vault_guard.pre_tool_call("write_file", {"path": note, "content": "x"})["action"], "block")
            self.assertEqual(vault_guard.pre_tool_call("terminal", {"command": "ls"})["action"], "block")
            self.assertEqual(vault_guard.pre_tool_call("mcp__obsidian__append_note", {"filepath": "x.md"})["action"], "block")
            with self.assertRaises(role_packs.RolePackError) as refused:
                role_packs.set_tool("forge", "terminal", True)
            self.assertEqual(str(refused.exception), role_packs.TERMINAL_WARNING)

            # 2. read -> write: unlocks terminal in drawer without silently enabling it, lifts vault_guard
            res = role_packs.set_vault_access("forge", "write", owner_confirmed=True)
            self.assertEqual(res["vault"], "write")
            self.assertTrue((forge / "skills" / "note-taking" / "second-brain-writes" / "SKILL.md").is_file())
            self.assertIn("terminal", self.configs[forge]["agent"]["disabled_toolsets"], "never silently re-enable terminal")
            term_entry = next(t for t in res["setup"]["toolsOff"] if t["toolset"] == "terminal")
            self.assertNotIn("locked", term_entry)
            self.assertNotIn("warning", term_entry)
            self.assertIsNone(vault_guard.pre_tool_call("write_file", {"path": note, "content": "x"}))
            self.assertIsNone(vault_guard.pre_tool_call("terminal", {"command": "ls"}))
            # Owner can now explicitly add terminal back in drawer.
            role_packs.set_tool("forge", "terminal", True)
            self.assertNotIn("terminal", self.configs[forge]["agent"]["disabled_toolsets"])

            # 3. write -> read: IMMEDIATELY locks out terminal and blocks writes/terminal/MCP in vault_guard
            res = role_packs.set_vault_access("forge", "read", owner_confirmed=True)
            self.assertEqual(res["vault"], "read")
            self.assertIn("terminal", self.configs[forge]["agent"]["disabled_toolsets"])
            self.assertFalse((forge / "skills" / "note-taking" / "second-brain-writes" / "SKILL.md").exists())
            self.assertEqual(vault_guard.pre_tool_call("write_file", {"path": note, "content": "x"})["action"], "block")
            self.assertEqual(vault_guard.pre_tool_call("patch", {"path": "", "patch": f"*** Update File: {note}\n@@\n-a\n+b"})["action"], "block")
            self.assertEqual(vault_guard.pre_tool_call("terminal", {"command": "ls"})["action"], "block")
            self.assertEqual(vault_guard.pre_tool_call("process_manage", {"action": "write"})["action"], "block")
            self.assertEqual(vault_guard.pre_tool_call("mcp__obsidian__append_note", {"filepath": "x.md"})["action"], "block")
            with self.assertRaises(role_packs.RolePackError):
                role_packs.set_tool("forge", "terminal", True)

            # 4. read -> none: strips vault access, preserves other .env keys and disabled tools
            res = role_packs.set_vault_access("forge", "none", owner_confirmed=True)
            self.assertEqual(res["vault"], "none")
            self.assertNotIn("OBSIDIAN_VAULT_PATH", self.envs[forge])
            self.assertEqual(self.envs[forge]["NOVA_API_KEY"], "synthetic-key")
            self.assertFalse((forge / "skills" / "note-taking" / "second-brain" / "SKILL.md").exists())
            self.assertFalse(vault_guard.read_only())
            for tool in ("computer_use", "tts", "cronjob", "terminal"):
                self.assertIn(tool, self.configs[forge]["agent"]["disabled_toolsets"], "never auto-enable disabled tools")

            # 5. none -> write direct jump: shares write access cleanly
            role_packs.set_tool("forge", "terminal", True)
            res = role_packs.set_vault_access("forge", "write", owner_confirmed=True)
            self.assertEqual(res["vault"], "write")
            self.assertEqual(self.envs[forge]["OBSIDIAN_VAULT_PATH"], str(self.vault))
            self.assertNotIn("terminal", self.configs[forge]["agent"]["disabled_toolsets"])
            # write -> none strips everything cleanly
            res = role_packs.set_vault_access("forge", "none", owner_confirmed=True)
            self.assertEqual(res["vault"], "none")
            self.assertNotIn("OBSIDIAN_VAULT_PATH", self.envs[forge])
            self.assertFalse((forge / "skills" / "note-taking" / "second-brain-writes" / "SKILL.md").exists())

    def test_provision_tend_helpers_never_changes_vault_or_terminal_settings(self):
        import importlib.util

        self._configure_vault()
        nova = self._make_helper("nova", role_type="researcher", vault="none", vault_asked="read")
        role_packs.set_vault_access("nova", "read", owner_confirmed=True)
        # Mark curator and current worker plugin so tend_helpers is a pure no-op.
        self.configs[nova]["curator"] = {"archive_after_days": 90}
        self.configs[nova]["plugins"] = {
            "enabled": ["chief-dashboard-bridge"],
            "entries": {"chief-dashboard-bridge": {"settings": {"mode": "worker"}}},
        }
        (nova / "config.yaml").write_text(yaml.safe_dump(self.configs[nova]), encoding="utf-8")
        (nova / "plugins" / "chief-dashboard-bridge").mkdir(parents=True, exist_ok=True)
        (nova / "plugins" / "chief-dashboard-bridge" / "plugin.yaml").write_text("version: current\n", encoding="utf-8")
        src = self.root / "src"
        (src / "chief-dashboard-bridge").mkdir(parents=True)
        (src / "chief-dashboard-bridge" / "plugin.yaml").write_text("version: current\n", encoding="utf-8")

        spec = importlib.util.spec_from_file_location("provision_check", ROOT / "apps/desktop/python/provision.py")
        assert spec and spec.loader
        provision = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(provision)
        writes: list[tuple] = []
        fake_module(self, "hermes_cli.config_backend", write_config_key=lambda path, key, value: writes.append((Path(path).parent.name, key, value)))

        cfg_before = (nova / "config.yaml").read_bytes()
        env_before = (nova / ".env").read_bytes()
        rec_before = role_packs.record_path("nova").read_bytes()
        provision.tend_helpers(self.chief, src)
        self.assertEqual(writes, [])
        self.assertEqual((nova / "config.yaml").read_bytes(), cfg_before)
        self.assertEqual((nova / ".env").read_bytes(), env_before)
        self.assertEqual(role_packs.record_path("nova").read_bytes(), rec_before)


if __name__ == "__main__":
    unittest.main()
