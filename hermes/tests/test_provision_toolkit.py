"""Installing the vendored Second Brain toolkit (apps/desktop/python/provision.py), without Hermes."""

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("provision", ROOT / "apps/desktop/python/provision.py")
provision = importlib.util.module_from_spec(spec)
spec.loader.exec_module(provision)
VENDOR = ROOT / "hermes/vendor/obsidian-second-brain"
BRIDGE = ROOT / "hermes/plugins/chief-dashboard-bridge"
SECOND_BRAIN = BRIDGE / "second_brain"
BUNDLED_SKILLS = BRIDGE / "skills"


class ToolkitInstallTests(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.dest = Path(self.temp.name) / "my skills" / "obsidian-second-brain"  # a space, as in many user folders

    def install(self):
        return provision.install_toolkit(VENDOR, self.dest, sys.executable, "C:/py/site-packages")

    def test_the_vendored_release_is_complete_and_attributed(self):
        meta = json.loads((VENDOR / "vendor.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["license"], "MIT")
        self.assertTrue((VENDOR / "LICENSE").read_text(encoding="utf-8").startswith("MIT License"))
        self.assertIn("Eugeniu Ghelbur", (VENDOR / "NOTICE.md").read_text(encoding="utf-8"))
        self.assertEqual(sorted(meta["routines"]), ["obsidian-health-check", "obsidian-morning", "obsidian-nightly", "obsidian-weekly"])
        self.assertFalse((VENDOR / "skills/research").exists(), "research skills need paid keys and downloads: left out")

    def test_skills_land_where_hermes_finds_them_and_never_call_uv(self):
        self.assertTrue(self.install())
        self.assertTrue((self.dest / "vault/obsidian-daily/SKILL.md").is_file())
        self.assertTrue((self.dest / "obsidian-nightly/SKILL.md").is_file())
        self.assertTrue((self.dest / "scripts/vault_health.py").is_file())
        self.assertTrue((self.dest / "references/ai-first-rules.md").is_file())
        for skill in self.dest.rglob("SKILL.md"):
            text = skill.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"uv run --directory", skill)
            self.assertNotIn(".hermes/skills/obsidian-second-brain", text, skill)

    def test_a_rewritten_call_runs_on_this_python(self):
        self.install()
        text = (self.dest / "meta/obsidian-health/SKILL.md").read_text(encoding="utf-8")
        import re

        m = re.search(r'PYTHONPATH="[^"]+" "([^"]+)" "([^"]+/scripts/vault_health\.py)"', text)
        self.assertIsNotNone(m, "the health skill names the interpreter and the quoted script path")
        vault = Path(self.temp.name) / "vault"
        (vault / "Notes").mkdir(parents=True)
        (vault / "Notes" / "a.md").write_text("---\ntype: note\n---\n# A\n", encoding="utf-8")
        out = subprocess.run([m.group(1), m.group(2), "--path", str(vault), "--json"], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('"total_notes": 1', out.stdout)

    def test_the_agents_own_python_is_named_without_a_path_so_updates_change_nothing(self):
        # The app's own Python lives in a folder named for its version, so naming it rewrote every toolkit file at
        # each update (and Fleet Health counted those as edits). The agent's `python` finds its packages itself.
        self.assertTrue(provision.install_toolkit(VENDOR, self.dest, "python", ""))
        text = (self.dest / "meta/obsidian-health/SKILL.md").read_text(encoding="utf-8")
        self.assertRegex(text, r'"python" "[^"]+/scripts/vault_health\.py"')
        self.assertNotIn("PYTHONPATH", text)
        self.assertNotIn("WindowsApps", text)
        self.assertEqual(provision.install_toolkit(VENDOR, self.dest, "python", ""), [], "the next version's start rewrites nothing")

    def test_owner_edits_are_kept_and_unedited_files_update(self):
        self.install()
        edited = self.dest / "vault/obsidian-daily/SKILL.md"
        edited.write_text("my own daily routine\n", encoding="utf-8")
        untouched = self.dest / "vault/obsidian-capture/SKILL.md"
        untouched.write_text(untouched.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(self.install(), [])
        self.assertEqual(edited.read_text(encoding="utf-8"), "my own daily routine\n")


class HelperTendingTests(unittest.TestCase):
    """What an update does to existing helpers (tend_helpers): the 90-day curator window where none is set, and a
    current copy of the worker-mode bridge where a helper has one. Nothing else."""

    def setUp(self):
        import yaml

        self.yaml = yaml
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.src = root / "src"
        (self.src / "chief-dashboard-bridge").mkdir(parents=True)
        (self.src / "chief-dashboard-bridge" / "plugin.yaml").write_text("version: new\n", encoding="utf-8")
        self.chief = root / "profiles" / "chief"
        self.chief.mkdir(parents=True)
        self.writes = []
        backend = type(sys)("hermes_cli.config_backend")
        backend.write_config_key = lambda path, key, value: self.writes.append((Path(path).parent.name, key, value))
        sys.modules.setdefault("hermes_cli", type(sys)("hermes_cli"))
        self.addCleanup(sys.modules.pop, "hermes_cli.config_backend", None)
        sys.modules["hermes_cli.config_backend"] = backend

    def helper(self, name, config, plugin=False):
        home = self.chief.parent / name
        home.mkdir()
        (home / "config.yaml").write_text(self.yaml.safe_dump(config), encoding="utf-8")
        if plugin:
            (home / "plugins" / "chief-dashboard-bridge").mkdir(parents=True)
            (home / "plugins" / "chief-dashboard-bridge" / "plugin.yaml").write_text("version: old\n", encoding="utf-8")
        return home

    def mint_record(self, name, record=None):
        records_dir = self.chief.parent.parent / "fleet" / "records"
        records_dir.mkdir(parents=True, exist_ok=True)
        path = records_dir / f"{name}.json"
        if isinstance(record, str):
            path.write_text(record, encoding="utf-8")
        else:
            path.write_text(json.dumps(record if record is not None else {"id": name, "roleType": "researcher"}), encoding="utf-8")
        return path

    def test_existing_helpers_get_only_the_safe_changes(self):
        worker = {"plugins": {"enabled": ["chief-dashboard-bridge"], "entries": {"chief-dashboard-bridge": {"settings": {"mode": "worker"}}}}}
        ada = self.helper("ada", {"model": {"provider": "x"}})
        nova = self.helper("nova", {**worker, "curator": {"archive_after_days": 45}}, plugin=True)
        vega = self.helper("vega", {"model": {}}, plugin=True)  # a copy the owner put there, not in worker mode
        changed = provision.tend_helpers(self.chief, self.src)
        self.assertEqual(self.writes, [("ada", "curator.archive_after_days", 90), ("vega", "curator.archive_after_days", 90)])
        self.assertEqual((nova / "plugins" / "chief-dashboard-bridge" / "plugin.yaml").read_text(encoding="utf-8"), "version: new\n")
        self.assertEqual((vega / "plugins" / "chief-dashboard-bridge" / "plugin.yaml").read_text(encoding="utf-8"), "version: old\n")
        self.assertFalse((ada / "plugins").exists(), "a helper without the guards doesn't get them by an update")
        self.assertIn("helper nova: guards updated", changed)
        self.assertNotIn("helper nova: guards updated", provision.tend_helpers(self.chief, self.src), "a current copy is left as it is")

    def test_tending_isolates_only_minted_worker_helpers_and_preserves_overrides(self):
        worker = {"plugins": {"enabled": ["chief-dashboard-bridge"], "entries": {"chief-dashboard-bridge": {"settings": {"mode": "worker"}}}}}
        # Minted helper in worker mode with unset isolation keys: gets both keys.
        self.helper("minted-unset", {**worker, "curator": {"archive_after_days": 90}}, plugin=True)
        self.mint_record("minted-unset")
        # Minted helper in worker mode where owner explicitly configured both keys: never overwritten.
        self.helper(
            "minted-owner",
            {
                **worker,
                "curator": {"archive_after_days": 90},
                "gateway": {"standalone": False},
                "kanban": {"dispatch_in_gateway": True},
            },
            plugin=True,
        )
        self.mint_record("minted-owner")
        # Minted helper NOT in worker mode (e.g. reverted pack): untouched.
        self.helper(
            "minted-off",
            {
                "plugins": {"entries": {"chief-dashboard-bridge": {"settings": {"mode": "off"}}}},
                "curator": {"archive_after_days": 90},
            },
        )
        self.mint_record("minted-off")
        # Pre-0.1.59 helper with NO mint record (even if owner turned worker guards on): never gets isolation keys.
        self.helper("legacy-plain", {"model": {"provider": "x"}, "curator": {"archive_after_days": 90}})
        self.helper("legacy-worker", {**worker, "curator": {"archive_after_days": 90}}, plugin=True)
        # Corrupt or mismatched mint record: treated as unminted, untouched.
        self.helper("bad-rec", {**worker, "curator": {"archive_after_days": 90}}, plugin=True)
        self.mint_record("bad-rec", "{not-json")
        self.helper("wrong-id", {**worker, "curator": {"archive_after_days": 90}}, plugin=True)
        self.mint_record("wrong-id", {"id": "someone-else"})

        changed = provision.tend_helpers(self.chief, self.src)
        self.assertEqual(
            self.writes,
            [
                ("minted-unset", "gateway.standalone", True),
                ("minted-unset", "kanban.dispatch_in_gateway", False),
            ],
        )
        self.assertIn("helper minted-unset: gateway standalone", changed)
        self.assertIn("helper minted-unset: kanban dispatch off", changed)
        for untouched in ("minted-owner", "minted-off", "legacy-plain", "legacy-worker", "bad-rec", "wrong-id"):
            self.assertFalse(
                any(entry.startswith(f"helper {untouched}: gateway") or entry.startswith(f"helper {untouched}: kanban") for entry in changed),
                f"{untouched} should not have gateway/kanban isolation changed: {changed}",
            )


class AdoptedInstallTests(unittest.TestCase):
    """An existing install the app takes over keeps its own skills and its own toolkit."""

    def setUp(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "profiles" / "chief"
        self.shared = self.root / "skills"
        (self.home / "skills").mkdir(parents=True)
        (self.home / "config.yaml").write_text(f"skills:\n  external_dirs:\n    - {self.shared.as_posix()}\n", encoding="utf-8")
        self.bundled = self.root / "bundled"
        for name in ("fleet-ops", "fleet-builder"):
            (self.bundled / "autonomous-ai-agents" / name).mkdir(parents=True)
            (self.bundled / "autonomous-ai-agents" / name / "SKILL.md").write_text(f"---\nname: {name}\nauthor: Chief Command Center\n---\n", encoding="utf-8")

    def test_a_same_named_skill_elsewhere_is_never_shadowed(self):
        mine = self.shared / "agents" / "fleet-ops" / "SKILL.md"
        mine.parent.mkdir(parents=True)
        mine.write_text("---\nname: fleet-ops\n---\nmine\n", encoding="utf-8")
        changed = provision.install_bundled_skills(self.bundled, self.home / "skills", provision.external_skill_dirs(self.home))
        self.assertEqual(changed, ["skill fleet-builder"])
        self.assertFalse((self.home / "skills" / "autonomous-ai-agents" / "fleet-ops").exists())
        self.assertEqual(mine.read_text(encoding="utf-8"), "---\nname: fleet-ops\n---\nmine\n")

    def test_the_install_s_own_toolkit_is_found(self):
        self.assertIsNone(provision.owner_toolkit(self.home))
        (self.shared / "obsidian-second-brain").mkdir(parents=True)
        self.assertEqual(provision.owner_toolkit(self.home), self.shared / "obsidian-second-brain")


class PluginCopyTests(unittest.TestCase):
    """The bridge plugin's copy into the profile never keeps a plain-text token (the agent's file tools can read it)."""

    def setUp(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.src = Path(self.temp.name) / "src" / "chief-dashboard-bridge"
        self.dst = Path(self.temp.name) / "profile" / "plugins" / "chief-dashboard-bridge"
        self.src.mkdir(parents=True)
        (self.src / "plugin.yaml").write_text("name: synthetic\n", encoding="utf-8")

    def test_a_legacy_token_is_removed_when_the_plugin_changes(self):
        self.dst.mkdir(parents=True)
        (self.dst / ".token").write_text("synthetic-not-a-credential", encoding="utf-8")
        self.assertTrue(provision.sync_plugin(self.src, self.dst))
        self.assertTrue((self.dst / "plugin.yaml").is_file())
        self.assertFalse((self.dst / ".token").exists())

    def test_a_legacy_token_is_removed_even_when_nothing_else_changed(self):
        provision.sync_plugin(self.src, self.dst)
        (self.dst / ".token").write_text("synthetic-not-a-credential", encoding="utf-8")
        self.assertFalse(provision.sync_plugin(self.src, self.dst))  # the copy is current
        self.assertFalse((self.dst / ".token").exists())


class BundledSkillsInstallTests(unittest.TestCase):
    """install_bundled_skills updates unedited app copies when bundled text changes, and never overwrites owner edits."""

    def setUp(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.src = root / "bundled"
        self.dest = root / "profile" / "skills"
        self.dest.mkdir(parents=True)
        for name in ("fleet-ops", "fleet-builder"):
            folder = self.src / "autonomous-ai-agents" / name
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"---\nname: {name}\nauthor: Chief Command Center\n---\nv1\n", encoding="utf-8")

    def test_unedited_copy_updates_and_owner_edited_copy_is_kept(self):
        self.assertEqual(provision.install_bundled_skills(self.src, self.dest), ["skill fleet-builder", "skill fleet-ops"])
        self.assertEqual(provision.install_bundled_skills(self.src, self.dest), [])

        # Owner customises fleet-ops; fleet-builder stays unedited.
        ops_target = self.dest / "autonomous-ai-agents" / "fleet-ops" / "SKILL.md"
        builder_target = self.dest / "autonomous-ai-agents" / "fleet-builder" / "SKILL.md"
        ops_target.write_text("---\nname: fleet-ops\nauthor: Chief Command Center\n---\nowner custom rules\n", encoding="utf-8")

        # Both bundled sources update to v2.
        for name in ("fleet-ops", "fleet-builder"):
            (self.src / "autonomous-ai-agents" / name / "SKILL.md").write_text(f"---\nname: {name}\nauthor: Chief Command Center\n---\nv2\n", encoding="utf-8")

        changed = provision.install_bundled_skills(self.src, self.dest)
        self.assertEqual(changed, ["skill fleet-builder"])
        self.assertIn("v2\n", builder_target.read_text(encoding="utf-8"), "unedited copy follows bundled update")
        self.assertIn("owner custom rules\n", ops_target.read_text(encoding="utf-8"), "owner-edited copy is never overwritten")
        self.assertEqual(provision.install_bundled_skills(self.src, self.dest), [])

    def test_preexisting_owner_skill_at_same_path_is_never_overwritten(self):
        ops_target = self.dest / "autonomous-ai-agents" / "fleet-ops" / "SKILL.md"
        ops_target.parent.mkdir(parents=True)
        ops_target.write_text("---\nname: fleet-ops\n---\nowner original\n", encoding="utf-8")

        changed = provision.install_bundled_skills(self.src, self.dest)
        self.assertEqual(changed, ["skill fleet-builder"])
        self.assertEqual(ops_target.read_text(encoding="utf-8"), "---\nname: fleet-ops\n---\nowner original\n")


def _expand_dirs(folders: list[str]) -> set[str]:
    dirs = set(folders)
    for folder in folders:
        p = Path(folder)
        while str(p.parent) != ".":
            p = p.parent
            dirs.add(p.as_posix())
    return dirs


class BundledVaultTemplateTests(unittest.TestCase):
    """The bundled Second Brain templates, folder maps and skills stay free of dead paths, retired models and phantom desks."""

    def test_template_manifests_match_files_on_disk(self):
        for folder_name in ("template", "template-wiki"):
            base = SECOND_BRAIN / folder_name
            manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
            files = set(manifest["files"])
            disk = {p.relative_to(base / "files").as_posix() for p in (base / "files").rglob("*") if p.is_file()}
            self.assertEqual(disk, files, f"{folder_name}/manifest.json files must match files on disk")
            self.assertLessEqual(set(manifest["keepExisting"]["files"]), files)
            self.assertLessEqual(set(manifest["keepExisting"]["folders"]), set(manifest["folders"]))

    def test_folder_maps_reference_only_template_folders(self):
        para_manifest = json.loads((SECOND_BRAIN / "template/manifest.json").read_text(encoding="utf-8"))
        para_dirs = _expand_dirs(para_manifest["folders"])
        para_keep_dirs = _expand_dirs(para_manifest["keepExisting"]["folders"])
        sb_py = (BRIDGE / "second_brain.py").read_text(encoding="utf-8")

        fm_new = re.search(r'_FOLDERMAP_NEW = """(.*?)"""', sb_py, re.S)
        self.assertIsNotNone(fm_new)
        self.assertIn("## Folder Map", fm_new.group(1))
        for folder in re.findall(r"`([^/`\n]+(?:/[^/`\n]+)*)/`", fm_new.group(1)):
            self.assertIn(folder, para_dirs, f"PARA _FOLDERMAP_NEW references missing folder `{folder}/`")

        fm_keep = re.search(r'_FOLDERMAP_KEEP = """(.*?)"""', sb_py, re.S)
        self.assertIsNotNone(fm_keep)
        self.assertIn("## Folder Map", fm_keep.group(1))
        for folder in re.findall(r"`([^/`\n]+(?:/[^/`\n]+)*)/`", fm_keep.group(1)):
            self.assertIn(folder, para_keep_dirs, f"PARA _FOLDERMAP_KEEP references missing folder `{folder}/`")

        wiki_manifest = json.loads((SECOND_BRAIN / "template-wiki/manifest.json").read_text(encoding="utf-8"))
        wiki_dirs = _expand_dirs(wiki_manifest["folders"])
        claude_md = (SECOND_BRAIN / "template-wiki/files/_CLAUDE.md").read_text(encoding="utf-8")
        sec1 = re.search(r"## Section 1 - Folder Map(.*?)## Section 2", claude_md, re.S)
        self.assertIsNotNone(sec1)
        for folder in re.findall(r"`([^/`\n]+(?:/[^/`\n]+)*)/`", sec1.group(1)):
            self.assertIn(folder, wiki_dirs, f"Wiki Folder Map references missing folder `{folder}/`")

    def test_pointer_files_and_bundled_skill_frontmatter_invariants_hold(self):
        para_ptr = (SECOND_BRAIN / "template/files/_CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(para_ptr.lstrip().startswith("# Rules for agents"))
        self.assertLess(len(para_ptr), 800)
        self.assertIn("[[AGENTS]]", para_ptr)

        wiki_ptr = (SECOND_BRAIN / "template-wiki/files/AGENTS.md").read_text(encoding="utf-8")
        self.assertTrue(wiki_ptr.lstrip().startswith("# Rules for agents"))
        self.assertLess(len(wiki_ptr), 800)
        self.assertIn("[[_CLAUDE]]", wiki_ptr)

        for skill_md in sorted(list(SECOND_BRAIN.glob("skill*/SKILL.md")) + list(BUNDLED_SKILLS.glob("*/*/SKILL.md"))):
            head = skill_md.read_text(encoding="utf-8")[:600]
            self.assertIn("author: Chief Command Center", head, f"{skill_md.relative_to(ROOT)} must declare Chief Command Center as author")

    def test_bundled_skills_and_templates_have_no_dead_skill_or_reference_paths(self):
        known_skills = {
            "second-brain",
            "second-brain-writes",
            "second-brain-drop",
            "second-brain-brief",
            "second-brain-analysis",
            "llm-wiki",
            "hermes-agent",
        }
        for folder in (BUNDLED_SKILLS, BRIDGE / "role_skills", VENDOR / "skills", VENDOR / "optional-skills"):
            if folder.is_dir():
                for skill_md in folder.rglob("SKILL.md"):
                    known_skills.add(skill_md.parent.name)

        skill_files = sorted(list(SECOND_BRAIN.glob("skill*/SKILL.md")) + [SECOND_BRAIN / "SOUL.md"] + list(BUNDLED_SKILLS.glob("*/*/SKILL.md")))
        for path in skill_files:
            text = path.read_text(encoding="utf-8")
            for name in set(re.findall(r"`((?:obsidian|second-brain|fleet)-[a-z0-9-]+)`", text)):
                self.assertIn(name, known_skills, f"{path.relative_to(ROOT)} references unknown skill `{name}`")

        # Toolkit reference files cited in the always-loaded second-brain skills must exist in the vendored toolkit.
        for skill_md in (SECOND_BRAIN / "skill/SKILL.md", SECOND_BRAIN / "skill-wiki/SKILL.md"):
            text = skill_md.read_text(encoding="utf-8")
            m = re.search(r"`\{\{toolkit\}\}/references/`\s*\(([^)]+)\)", text)
            self.assertIsNotNone(m, skill_md)
            for ref in re.findall(r"`([^`]+\.md)`", m.group(1)):
                self.assertTrue((VENDOR / "references" / ref).is_file(), f"{skill_md.relative_to(ROOT)} cites missing reference `{ref}`")

        # Concrete template file paths named in skills must exist in the matching template manifest.
        para_files = set(json.loads((SECOND_BRAIN / "template/manifest.json").read_text(encoding="utf-8"))["files"])
        wiki_files = set(json.loads((SECOND_BRAIN / "template-wiki/manifest.json").read_text(encoding="utf-8"))["files"])
        self.assertIn("Templates/Weekly review.md", para_files)
        self.assertIn("40 Knowledge/SCHEMA.md", para_files)
        for rel in ("templates/Source.md", "templates/Task.md", "wiki/reviews/Current Analysis.md", "drop/README.md"):
            self.assertIn(rel, wiki_files)

    def test_bundled_templates_and_skills_contain_no_retired_models_or_placeholder_desks(self):
        retired_models = re.compile(
            r"\b(?:"
            r"claude-(?:2|3(?:\.[057])?|instant|sonnet|opus|haiku)[\w.-]*"
            r"|gpt-(?:3(?:\.5)?|4(?:o|[\w.-]*)?|5[\w.-]*)"
            r"|o[134]-(?:mini|preview|pro)"
            r"|gemini-(?:1(?:\.5)?|2(?:\.[05])?|pro|flash)[\w.-]*"
            r"|deepseek-(?:r1|v[23]|chat|reasoner)[\w.-]*"
            r"|llama-[23][\w.-]*"
            r"|mistral-[\w.-]+"
            r"|qwen-?\d[\w.-]*"
            r")\b",
            re.IGNORECASE,
        )
        placeholder_desks = re.compile(
            r"(?:"
            r"\b(?:desk|bot|helper)\b[^\n]{0,40}\bdoesn't exist yet\b"
            r"|\bdoesn't exist yet\b[^\n]{0,40}\b(?:desk|bot|helper)\b"
            r"|\b(?:placeholder|phantom)\s+(?:desk|bot|helper)\b"
            r"|\bdesk\b[^\n]{0,30}\bnot (?:built|minted|created) yet\b"
            r")",
            re.IGNORECASE,
        )
        local_paths = re.compile(r"(?:[A-Za-z]:\\(?:Users|Program Files|Windows)\\|/(?:Users|home)/[A-Za-z0-9._-]+/)")

        files = sorted(p for root in (SECOND_BRAIN, BUNDLED_SKILLS) for p in root.rglob("*") if p.is_file() and p.suffix in (".md", ".json", ".base", ".py"))
        self.assertTrue(files)
        for path in files:
            text = path.read_text(encoding="utf-8")
            rel = path.relative_to(ROOT).as_posix()
            self.assertIsNone(retired_models.search(text), f"{rel} mentions a hard-coded/retired model name")
            self.assertIsNone(placeholder_desks.search(text), f"{rel} mentions a placeholder or non-existent desk")
            self.assertIsNone(local_paths.search(text), f"{rel} contains a local machine path")


if __name__ == "__main__":
    unittest.main()
