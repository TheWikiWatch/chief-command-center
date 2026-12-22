"""Contract check for abilities.py (Settings → Tools, "What the chief can do") against a real Hermes runtime: each
switch takes away exactly its own tools and gives them back, the ones Hermes leaves off can be added without losing
the rest, the browser really goes with the terminal, and a missing driver reads as "setup". Offline: nothing is
downloaded.

    set HERMES_HOME=<temp>\\profiles\\chief
    <payload>\\tools\\python-...\\python.exe hermes\\tests\\contract\\run_abilities_contract.py <payload dir>

Uses a throwaway home only. Exit 0 = the contract holds.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path

payload = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(payload / "hermes-agent"), str(payload / "venv" / "Lib" / "site-packages")]
home = Path(os.environ["HERMES_HOME"]).resolve()
assert home.parent.name == "profiles" and home.name == "chief", "HERMES_HOME must be <root>/profiles/chief"
home.mkdir(parents=True, exist_ok=True)
for name in list(os.environ):
    if name.endswith(("_API_KEY", "_KEY", "_URL")) or name in ("HERMES_CUA_DRIVER_CMD", "HERMES_KANBAN_TASK"):
        os.environ.pop(name, None)
# As provision.py leaves the chief's profile, with an MCP server of the owner's.
(home / "config.yaml").write_text("toolsets: [hermes-cli, kanban]\nmcp_servers:\n  example:\n    url: https://example.com/mcp\n", encoding="utf-8")

plugin = Path(__file__).resolve().parents[2] / "plugins" / "chief-dashboard-bridge"
package = types.ModuleType("bridge")
package.__path__ = [str(plugin)]
sys.modules["bridge"] = package


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"bridge.{name}", plugin / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"bridge.{name}"] = module
    spec.loader.exec_module(module)
    return module


data = load("data")
data.chief_home = lambda root=None: home
data.profiles_dir = lambda root=None: home.parent
hermes_api = load("hermes_api")
load("settings")
load("tools_settings")
abilities = load("abilities")

from gateway.platform_registry import PlatformEntry, platform_registry
from hermes_cli.config import load_config, save_config
from hermes_cli.plugins import discover_plugins
from tools.schemas import get_tool_definitions
from tools.toolsets import _get_platform_tools, _select_tool_names

discover_plugins()
# In a gateway the plugin registers it (adapter.register_platform).
platform_registry.register(PlatformEntry(name="command_center", label="Command Center", adapter_factory=lambda c: None, check_fn=lambda: True, source="plugin"))

failures: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("ok   " if cond else "FAIL ") + name + (f"  ({str(detail)[:400]})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def selection() -> tuple[list[str], list[str]]:
    """What the gateway hands an agent for a turn (gateway/run_turn._resolve_turn_toolsets)."""
    config = load_config()
    return sorted(_get_platform_tools(config, "command_center")), (config.get("agent") or {}).get("disabled_toolsets") or []


def allowed() -> set[str]:
    enabled, disabled = selection()
    return _select_tool_names(enabled, disabled or None, True)


def rows(answer: dict | None = None) -> dict[str, dict]:
    return {a["id"]: a for a in (answer or abilities.get_abilities())["abilities"]}


base = allowed()
first = abilities.guarded(abilities.get_abilities)
check("the abilities read", first.get("ok") is True, first)
state = rows(first)
extras = {"watch", "videos", "x"}
check("the ordinary ones are on and the extras off", {i for i, a in state.items() if not a["on"]} == extras, state)
check("no check breaks", all(a["status"] != "unknown" for a in state.values()), state)
check(
    "computer use is on, and waits for its driver", state["computer"] == {"id": "computer", "on": True, "status": "setup", "blockedBy": ""}, state["computer"]
)
check("the browser waits for Chromium", state["browser"]["status"] == "setup", state["browser"])
check("every toolset an ability names exists", all(_select_tool_names([t], None, True) for a in abilities.ABILITIES for t in a.toolsets))

for ability in abilities.ABILITIES:
    if ability.id in extras:
        continue
    own = _select_tool_names(list(ability.toolsets), None, True) & base
    before = selection()[0]
    off = rows(abilities.set_ability(ability.id, False))
    check(f"{ability.id} off takes away its own tools and no others", base - allowed() == own and own, sorted(base - allowed()))
    check(f"{ability.id} off reads as off", off[ability.id]["on"] is False)
    # The gateway keys a conversation's agent on this list: a changed one is what makes the next message notice.
    check(f"{ability.id} off changes what a conversation is keyed on", selection()[0] != before)
    on = rows(abilities.set_ability(ability.id, True))
    check(f"{ability.id} on gives them back", allowed() == base and on[ability.id]["on"] is True, sorted(base ^ allowed()))

abilities.set_ability("commands", False)
enabled, disabled = selection()
sent = {t["function"]["name"] for t in get_tool_definitions(enabled_toolsets=enabled, disabled_toolsets=disabled, quiet_mode=True)}
check("without commands Hermes sends no browser", "browser_exec" not in sent and "terminal" not in sent, sorted(sent))
check("and the browser's row says why", rows()["browser"]["blockedBy"] == "commands", rows()["browser"])
abilities.set_ability("commands", True)

for extra, tool in (("watch", "video_analyze"), ("videos", "video_generate"), ("x", "x_search")):
    abilities.set_ability(extra, True)
    check(f"{extra} on adds it and loses nothing", tool in allowed() and base <= allowed(), sorted(base - allowed()))
check("the owner's MCP server stays", "example" in selection()[0], selection()[0])
# With a saved list, a tool that was off while it was written comes back too.
abilities.set_ability("files", False)
abilities.set_ability("x", False)
abilities.set_ability("x", True)
abilities.set_ability("files", True)
check("one that was off while the list was saved comes back", base <= allowed(), sorted(base - allowed()))
for extra in sorted(extras):
    abilities.set_ability(extra, False)
check("the extras go off again", allowed() == base, sorted(base ^ allowed()))

config = load_config()
config["platform_toolsets"]["command_center"] = [t for t in config["platform_toolsets"]["command_center"] if t != "x_search"] + ["no_mcp"]
config.setdefault("agent", {})["disabled_toolsets"] = []
save_config(config)
abilities.set_ability("x", True)
check("MCP servers someone turned off stay off", "example" not in selection()[0], selection()[0])
check("an unknown tool is refused", abilities.guarded(lambda: abilities.set_ability("nope", True)) == {"ok": False, "error": "Unknown tool."})
missing = []
for module, names in hermes_api.CAPABILITIES["tool switches"].items():
    for name in names or ("",):
        try:
            hermes_api.get(module, name)
        except hermes_api.HermesMissing as exc:
            missing.append(str(exc))
check("every Hermes name it uses is there", not missing, missing)

print(json.dumps({"failures": failures}))
sys.exit(1 if failures else 0)
