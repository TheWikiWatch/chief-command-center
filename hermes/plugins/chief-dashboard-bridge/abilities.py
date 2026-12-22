"""Settings → Tools: what the chief can do, each with a switch, and the ones that need setting up.

Hermes hides a tool it can't run, so "switched on" and "ready" are two different things: computer use is on by
default, and still missing from every conversation until its driver is installed (or after a Hermes upgrade asks for a
newer one). Each ability therefore carries both, and what would make it ready.

- Off is `agent.disabled_toolsets`, the list the helpers' switches use (role_packs.py). Hermes subtracts it last, so it
  holds in chats and routines alike.
- On takes the name back out. A toolset Hermes leaves off by default (video, X) also has to be in the chat platform's
  saved list, and that list replaces Hermes's own: it is always saved whole, with Hermes's own writer.
- A switch reaches open conversations with the next message: the toolsets are part of what Hermes keys a cached agent on.
"""

from __future__ import annotations

import errno
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import hermes_api
from .data import chief_config_scope
from .tools_settings import _WRITE_LOCK

logger = logging.getLogger("chief-dashboard-bridge")

PLATFORM = "command_center"


@dataclass(frozen=True)
class Ability:
    id: str
    toolsets: tuple[str, ...]
    # The tool whose own check says whether it can run, and what is missing when it can't.
    probe: str = ""
    missing: str = ""  # service | model
    # A program Hermes downloads for it (its name in Hermes's package manager).
    package: str = ""
    # Another ability it can't work without.
    needs: str = ""


ABILITIES: tuple[Ability, ...] = (
    Ability("web", ("web",), probe="web_search", missing="service"),
    # Hermes drops browser_exec from a conversation without the terminal: it runs code on this PC.
    Ability("browser", ("browser",), package="chromium", needs="commands"),
    Ability("computer", ("computer_use",), package="cua-driver"),
    Ability("files", ("file",)),
    # One switch: with only the terminal off, the same commands still run through code.
    Ability("commands", ("terminal", "code_execution")),
    Ability("see", ("vision",), probe="vision_analyze", missing="model"),
    Ability("images", ("image_gen",), probe="image_generate", missing="service"),
    Ability("speech", ("tts",), probe="text_to_speech", missing="service"),
    Ability("helpers", ("delegation",)),
    Ability("routines", ("cronjob",)),
    Ability("history", ("session_search",)),
    Ability("watch", ("video",), probe="video_analyze", missing="model"),
    Ability("videos", ("video_gen",), probe="video_generate", missing="service"),
    Ability("x", ("x_search",), probe="x_search", missing="service"),
)
_BY_ID = {a.id: a for a in ABILITIES}


class AbilityError(ValueError):
    pass


def _ability(ability_id: str) -> Ability:
    found = _BY_ID.get(str(ability_id or ""))
    if not found:
        raise AbilityError("Unknown tool.")
    return found


def _enabled(config: dict[str, Any]) -> set[str]:
    resolve = hermes_api.get("tools.toolsets", "_get_platform_tools")
    return set(resolve(config, PLATFORM, include_default_mcp_servers=False))


def _disabled(config: dict[str, Any]) -> list[str]:
    agent = config.get("agent")
    parse = hermes_api.get("agent.skill_utils", "parse_config_string_list")
    return [str(t) for t in parse((agent if isinstance(agent, dict) else {}).get("disabled_toolsets")) or []]


# ---------------------------------------------------------------- is it ready?


def _package_status(name: str) -> str:
    """ready | setup | update: whether the version this Hermes needs is installed, an older one is, or none."""
    if name == "chromium":
        # Also a browser of the owner's own (browser.executable_path).
        if hermes_api.get("hermes_cli.browser_runtime", "chromium_executable")():
            return "ready"
    elif hermes_api.get("tools.computer_use.tool", "check_computer_use_requirements")():
        return "ready"
    older = hermes_api.get("pm.install", "installed_package")(name, allow_outdated=True)
    return "update" if older is not None else "setup"


def _status(ability: Ability) -> str:
    """ready, or what is missing. A check that breaks says "unknown": never "ready" on a guess."""
    try:
        if ability.package:
            return _package_status(ability.package)
        if not ability.probe:
            return "ready"
        entry = hermes_api.get("tools.registry", "registry").get_entry(ability.probe)
        if entry is None:
            return "unknown"
        return "ready" if entry.check_fn is None or entry.check_fn() else ability.missing
    except Exception:
        logger.warning("tools: the check for %s failed", ability.id, exc_info=True)
        return "unknown"


def _view(config: dict[str, Any]) -> list[dict[str, Any]]:
    enabled = _enabled(config)
    on = {a.id: any(t in enabled for t in a.toolsets) for a in ABILITIES}
    return [{"id": a.id, "on": on[a.id], "status": _status(a), "blockedBy": a.needs if a.needs and not on[a.needs] else ""} for a in ABILITIES]


def get_abilities() -> dict[str, Any]:
    with chief_config_scope():
        # Every tool registers on this import; a gateway that hasn't answered a message yet may not have done it.
        hermes_api.get("tools.schemas")
        config = hermes_api.get("hermes_cli.config", "load_config")() or {}
        return {"ok": True, "abilities": _view(config), "setup": setup_status()["setup"]}


# ---------------------------------------------------------------- the switch


def set_ability(ability_id: str, on: bool) -> dict[str, Any]:
    ability = _ability(ability_id)
    load = hermes_api.get("hermes_cli.config", "load_config")
    save = hermes_api.get("hermes_cli.config", "save_config")
    with _WRITE_LOCK, chief_config_scope():
        config = load() or {}
        current = _disabled(config)
        if on:
            wanted = [t for t in current if t not in ability.toolsets]
        else:
            wanted = current + [t for t in ability.toolsets if t not in current]
        if wanted != current:
            if not isinstance(config.get("agent"), dict):
                config["agent"] = {}
            config["agent"]["disabled_toolsets"] = wanted
            save(config)
            config = load() or {}
        if on and not set(ability.toolsets) <= _enabled(config):
            _add_to_platform(config, ability.toolsets)
            config = load() or {}
        enabled = _enabled(config)
        kept = set(ability.toolsets) <= enabled if on else not set(ability.toolsets) & enabled
    if not kept:
        logger.warning("tools: %s did not turn %s", ability.id, "on" if on else "off")
        raise AbilityError("That wasn't saved. Try again.")
    logger.info("tools: %s %s", ability.id, "on" if on else "off")
    return get_abilities()


def _add_to_platform(config: dict[str, Any], toolsets: tuple[str, ...]) -> None:
    saved = config.get("platform_toolsets")
    before = saved.get(PLATFORM) if isinstance(saved, dict) else None
    # Hermes's writer drops "no_mcp" (its picker can't show it); here nobody asked for the MCP servers back.
    no_mcp = isinstance(before, list) and "no_mcp" in before
    hermes_api.get("hermes_cli.tools_config", "_save_platform_tools")(config, PLATFORM, _enabled(config) | set(toolsets))
    if no_mcp:
        config["platform_toolsets"][PLATFORM].append("no_mcp")
        hermes_api.get("hermes_cli.config", "save_config")(config)


# ---------------------------------------------------------------- setting one up


_job_lock = threading.Lock()
_job: dict[str, Any] | None = None


def setup_status() -> dict[str, Any]:
    with _job_lock:
        return {"ok": True, "setup": dict(_job) if _job else None}


def start_setup(ability_id: str) -> dict[str, Any]:
    """Download the program an ability needs, in the background. One at a time; asking again returns the same one."""
    global _job
    ability = _ability(ability_id)
    if not ability.package:
        raise AbilityError("There is nothing to set up for this one.")
    with _job_lock:
        if _job and _job["state"] == "running":
            if _job["id"] != ability.id:
                raise AbilityError("Another tool is being set up. Try again when it's done.")
            return {"ok": True, "setup": dict(_job)}
        job = _job = {"id": ability.id, "state": "running", "stage": "download", "received": 0, "total": 0, "error": ""}
        view = dict(job)
    threading.Thread(target=_run_setup, args=(ability, job), name="chief-tool-setup", daemon=True).start()
    return {"ok": True, "setup": view}


def _run_setup(ability: Ability, job: dict[str, Any]) -> None:
    def update(**values: Any) -> None:
        with _job_lock:
            job.update(values)

    def progress(stage: str, done: int, total: int, _label: str = "") -> None:
        if stage == "download":
            update(stage=stage, received=int(done or 0), total=int(total or 0))
        else:
            update(stage="install")

    try:
        with chief_config_scope():
            hermes_api.get("pm", "ensure")(ability.package, explicit=True, progress=progress)
            update(stage="check")
            problem = _problem_after_setup(ability)
            # Hermes remembers for a while that the tool couldn't run.
            hermes_api.get("agent.tool_snapshot", "reprobe_tool_availability")()
    except Exception as exc:
        logger.warning("tools: setting up %s failed", ability.id, exc_info=True)
        update(state="error", error=_plain_error(exc))
        return
    if problem:
        logger.warning("tools: %s was installed but isn't ready: %s", ability.id, problem)
        update(state="error", error="It was installed, but it doesn't work on this PC yet. Try again, or restart the PC first.")
        return
    logger.info("tools: %s is set up", ability.id)
    update(state="done")


def _problem_after_setup(ability: Ability) -> str:
    if _package_status(ability.package) != "ready":
        return "Hermes still doesn't find it"
    if ability.id == "computer":
        contract = hermes_api.get("tools.computer_use.cua_backend_driver", "cua_driver_runtime_contract_status")()
        if not contract.get("ready"):
            return str(contract.get("reason") or "the driver doesn't answer")
    return ""


def _plain_error(exc: BaseException) -> str:
    """Hermes's installer runs in a worker, so an error may arrive as its text only."""
    names = " ".join(c.__name__ for c in type(exc).__mro__)
    text = str(exc).lower()
    if getattr(exc, "errno", None) == errno.ENOSPC or "no space left" in text or "not enough space" in text:
        return "There isn't enough free space on this PC."
    if "HashError" in names or "sha256" in text or "hash mismatch" in text:
        return "The download was damaged, so it wasn't used. Try again."
    if "DownloadError" in names or isinstance(exc, (ConnectionError, TimeoutError)) or "download" in text:
        return "The download didn't finish. Check the internet connection and try again."
    return "It couldn't be set up. Try again."


def guarded(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return fn()
    except AbilityError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception:
        logger.warning("tools: the request failed", exc_info=True)
        return {"ok": False, "error": "Couldn't reach the chief's tools in Hermes. Try again."}
