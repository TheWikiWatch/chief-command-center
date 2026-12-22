"""Settings → Tools, "What the chief can do" (abilities.py): the set-up job, its errors, and what a row says. The
switches themselves run against a real Hermes in contract/run_abilities_contract.py."""

import contextlib
import importlib
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "hermes/plugins/chief-dashboard-bridge"
package = types.ModuleType("test_abilities_plugin")
package.__path__ = [str(PLUGIN)]
sys.modules.setdefault(package.__name__, package)
if "hermes_constants" not in sys.modules:
    constants = types.ModuleType("hermes_constants")
    constants.get_default_hermes_root = lambda: str(ROOT / "hermes/tests/.runtime/hermes")
    constants.named_profile_is_deleted = lambda _: False
    sys.modules["hermes_constants"] = constants
abilities = importlib.import_module("test_abilities_plugin.abilities")


@contextlib.contextmanager
def chief_scope():
    yield Path("chief")


class HashError(RuntimeError):
    """Named like the installer's own."""


class AbilityTests(unittest.TestCase):
    def setUp(self):
        abilities._job = None
        self.addCleanup(setattr, abilities, "_job", None)
        self.installed = False
        self.older = None
        self.reprobed = 0
        self.contract = {"ready": True}
        self.hermes = {
            ("tools.computer_use.tool", "check_computer_use_requirements"): lambda: self.installed,
            ("tools.computer_use.cua_backend_driver", "cua_driver_runtime_contract_status"): lambda: self.contract,
            ("pm.install", "installed_package"): lambda name, allow_outdated=False: self.older,
            ("agent.tool_snapshot", "reprobe_tool_availability"): self._reprobe,
        }
        for p in (
            patch.object(abilities, "chief_config_scope", chief_scope),
            patch.object(abilities.hermes_api, "get", lambda module, name="": self.hermes[(module, name)]),
        ):
            p.start()
            self.addCleanup(p.stop)

    def _reprobe(self):
        self.reprobed += 1

    def finish(self):
        for thread in [t for t in threading.enumerate() if t.name == "chief-tool-setup"]:
            thread.join(10)
        return abilities.setup_status()["setup"]

    def test_a_driver_reads_as_missing_outdated_or_ready(self):
        computer = abilities._ability("computer")
        self.assertEqual(abilities._status(computer), "setup")
        self.older = object()  # an earlier Hermes installed one this Hermes doesn't take
        self.assertEqual(abilities._status(computer), "update")
        self.installed = True
        self.assertEqual(abilities._status(computer), "ready")

    def test_a_check_that_breaks_is_never_ready(self):
        def broken():
            raise RuntimeError("boom")

        self.hermes[("tools.computer_use.tool", "check_computer_use_requirements")] = broken
        with self.assertLogs("chief-dashboard-bridge", level="WARNING"):
            self.assertEqual(abilities._status(abilities._ability("computer")), "unknown")

    def test_a_setup_downloads_once_reports_and_makes_hermes_look_again(self):
        started, go = threading.Event(), threading.Event()
        calls = []

        def ensure(name, *, explicit, progress):
            calls.append((name, explicit))
            progress("download", 5, 10, "x")
            started.set()
            go.wait(10)
            progress("unpack", 0, 0, "x")
            self.installed = True

        self.hermes[("pm", "ensure")] = ensure
        self.assertEqual(abilities.start_setup("computer")["setup"]["state"], "running")
        self.assertTrue(started.wait(10))
        self.assertEqual({k: abilities.setup_status()["setup"][k] for k in ("stage", "received", "total")}, {"stage": "download", "received": 5, "total": 10})
        abilities.start_setup("computer")  # a second tap joins the first
        with self.assertRaises(abilities.AbilityError):
            abilities.start_setup("browser")
        go.set()
        self.assertEqual(self.finish()["state"], "done")
        self.assertEqual(calls, [("cua-driver", True)])
        self.assertEqual(self.reprobed, 1)

    def test_a_failed_setup_says_why_in_plain_words_and_can_be_tried_again(self):
        cases = [
            (OSError(28, "No space left on device"), "There isn't enough free space on this PC."),
            (HashError("sha256 of E:\\synthetic\\x.zip"), "The download was damaged, so it wasn't used. Try again."),
            (ConnectionError("reset"), "The download didn't finish. Check the internet connection and try again."),
            (RuntimeError("E:\\synthetic\\secret"), "It couldn't be set up. Try again."),
        ]
        for error, said in cases:

            def ensure(name, *, explicit, progress, error=error):
                raise error

            self.hermes[("pm", "ensure")] = ensure
            with self.assertLogs("chief-dashboard-bridge", level="WARNING"):
                abilities.start_setup("computer")
                job = self.finish()
            self.assertEqual((job["state"], job["error"]), ("error", said))

    def test_an_installed_driver_that_does_not_answer_is_not_called_done(self):
        def ensure(name, *, explicit, progress):
            self.installed = True

        self.hermes[("pm", "ensure")] = ensure
        self.contract = {"ready": False, "reason": "manifest check failed"}
        with self.assertLogs("chief-dashboard-bridge", level="WARNING"):
            abilities.start_setup("computer")
            self.assertEqual(self.finish()["state"], "error")

    def test_only_what_needs_a_program_can_be_set_up(self):
        for ability in ("files", "nope", ""):
            answer = abilities.guarded(lambda ability=ability: abilities.start_setup(ability))
            self.assertFalse(answer["ok"])
        self.assertIsNone(abilities.setup_status()["setup"])


if __name__ == "__main__":
    unittest.main()
