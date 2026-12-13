"""Hermes 1.0 imports the bridge package again while the gateway is serving (a second plugin discovery when the embedded
kanban dispatcher starts). Its loader drops the package and every submodule from sys.modules and runs __init__ afresh.
The copy already serving must stay the only one: an import inside one of its functions has to reach its own modules,
or a reply's draft frames land in a store the server never reads.

Each case runs in a child interpreter, so the package is loaded exactly the way Hermes's loader does it.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "hermes" / "plugins" / "chief-dashboard-bridge"

# hermes_plugins.<slug>, loaded like hermes_cli/plugins_loader.py `_load_directory_module` (evict, then exec).
CHILD = textwrap.dedent(
    """
    import importlib.util, json, sys, types
    plugin = sys.argv[1]
    constants = types.ModuleType("hermes_constants")
    constants.get_default_hermes_root = lambda: plugin
    constants.named_profile_is_deleted = lambda _: False
    sys.modules["hermes_constants"] = constants
    try:
        import yaml  # noqa: F401
    except ImportError:
        yaml = types.ModuleType("yaml")
        yaml.load = lambda text, **kwargs: json.loads(text)
        loader = types.ModuleType("yaml.loader")
        loader.SafeLoader = object
        sys.modules["yaml"] = yaml
        sys.modules["yaml.loader"] = loader
    NAME = "hermes_plugins.chief_dashboard_bridge"
    if "hermes_plugins" not in sys.modules:
        ns = types.ModuleType("hermes_plugins")
        ns.__path__ = []
        sys.modules["hermes_plugins"] = ns

    def load():
        for name in list(sys.modules):
            if name == NAME or name.startswith(NAME + "."):
                sys.modules.pop(name, None)
        spec = importlib.util.spec_from_file_location(NAME, plugin + "/__init__.py", submodule_search_locations=[plugin])
        module = importlib.util.module_from_spec(spec)
        module.__package__ = NAME
        module.__path__ = [plugin]
        sys.modules[NAME] = module
        spec.loader.exec_module(module)
        return module
    """
)


def run_child(body: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-c", CHILD + textwrap.dedent(body), str(PLUGIN)], capture_output=True, text=True, timeout=120)


class PluginReloadTests(unittest.TestCase):
    def test_a_second_import_while_serving_keeps_the_serving_copy(self):
        result = run_child(
            """
            first = load()
            chat_state = importlib.import_module(NAME + ".chat_state")
            # What a successful register() leaves: a running server, and this copy named as the serving one.
            first._server = object()
            sys.modules[first._LIVE_KEY] = first
            second = load()
            # The adapter's `from .chat_state import record_draft` resolves through sys.modules.
            assert importlib.import_module(NAME + ".chat_state") is chat_state, "chat_state is a fresh copy"
            assert sys.modules[NAME] is first, "the package is a fresh copy"
            assert second.register is first.register, "the new load registers on its own"
            assert importlib.import_module(NAME + ".server") is first.server
            print("ok")
            """
        )
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assertIn("ok", result.stdout)

    def test_a_copy_that_never_served_is_replaced_as_before(self):
        result = run_child(
            """
            first = load()
            chat_state = importlib.import_module(NAME + ".chat_state")
            second = load()
            assert second is not first and sys.modules[NAME] is second
            assert importlib.import_module(NAME + ".chat_state") is not chat_state
            assert second.register is not first.register
            print("ok")
            """
        )
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assertIn("ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
