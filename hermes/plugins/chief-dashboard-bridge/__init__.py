"""Chief Command Center loopback bridge: an HTTP server inside the chief's gateway.

No model, no SOUL. Registers the Command Center messaging platform (the app's chat), reads profiles, kanban
and the Command Center session, injects the owner's turns, and sends phone alerts. If Command Center is disabled
it falls back to a Discord DM session. Its one toolset, `fleet` (fleet.py), lets the chief mint, re-pin,
retire and restore its workers through the same code as the dashboard.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import types
from pathlib import Path

# Hermes 1.0 discovers plugins again while the gateway is serving (when its embedded kanban dispatcher starts) and
# imports this package afresh: it first drops the package and every submodule from sys.modules. The copy that is
# already serving keeps its server, adapter and state, but an import inside one of its functions
# (`from .chat_state import record_draft`) then reached the fresh copy's modules, so a reply's draft frames landed in
# a store the server never reads. When a copy is already serving in this process, its modules go back into
# sys.modules and it answers for this load too: one copy per process, whatever Hermes imports.
_LIVE_KEY = "_chief_dashboard_bridge_live"


def _serving_copy() -> types.ModuleType | None:
    earlier = sys.modules.get(_LIVE_KEY)
    if not isinstance(earlier, types.ModuleType) or earlier.__name__ != __name__ or getattr(earlier, "_server", None) is None:
        return None
    mine = [os.path.normcase(os.path.realpath(p)) for p in (globals().get("__path__") or [])]
    theirs = [os.path.normcase(os.path.realpath(p)) for p in (getattr(earlier, "__path__", None) or [])]
    return earlier if mine == theirs else None


def _restore_modules(package: types.ModuleType) -> None:
    prefix = package.__name__ + "."
    pending = [package]
    while pending:
        module = pending.pop()
        for value in list(vars(module).values()):
            if isinstance(value, types.ModuleType) and value.__name__.startswith(prefix) and sys.modules.get(value.__name__) is not value:
                sys.modules[value.__name__] = value
                pending.append(value)
    sys.modules[package.__name__] = package


_earlier = _serving_copy()
if _earlier is not None:
    _restore_modules(_earlier)

from .server import BridgeServer, note_legacy  # noqa: E402  (after the restore: the serving copy's module)

logger = logging.getLogger("chief-dashboard-bridge")

_server: BridgeServer | None = None
_register_lock = threading.Lock()


def _argv_tokens() -> list[str]:
    return [str(a).lower() for a in sys.argv]


def _is_gateway_run(argv: list[str]) -> bool:
    # With python -m gateway.run, argv[0] becomes .../gateway/run.py. Require
    # Python's module spec too so another script named run.py cannot qualify.
    spec = getattr(sys.modules.get("__main__"), "__spec__", None)
    if getattr(spec, "name", None) == "gateway.run":
        return True
    try:
        idx = argv.index("gateway")
    except ValueError:
        return False
    return idx + 1 < len(argv) and argv[idx + 1] == "run"


def _running_in_gateway() -> bool:
    from .data import is_chief_home
    import hermes_constants

    argv = _argv_tokens()
    if "serve" in argv or "--sessions-only" in argv:
        return False
    if not _is_gateway_run(argv):
        return False
    process_home = getattr(hermes_constants, "get_routing_process_hermes_home", None)
    if process_home is None:
        process_home = getattr(hermes_constants, "get_process_hermes_home", None)
    # Process-wide bearer and voice config must never come from a multiplexer
    # merely visiting Chief's context on a shared worker.
    home = process_home() if process_home else os.environ.get("HERMES_HOME")
    return bool(home and is_chief_home() and is_chief_home(Path(home)))


LOG_BYTES = 2 * 1024 * 1024
LOG_KEEP = 3


class _Fallback(logging.Formatter):
    """Hermes's redacting formatter, or the plain one when it fails: a formatter that raises loses the line entirely
    (the redaction looks parts of Hermes up as it formats, which a partial import can lack)."""

    def __init__(self, inner: logging.Formatter, fmt: str):
        super().__init__(fmt)
        self.inner = inner

    def format(self, record: logging.LogRecord) -> str:
        try:
            return self.inner.format(record)
        except Exception:
            return super().format(record)


def attach_log_file(home) -> logging.Handler | None:
    """The bridge's own rotating log in the chief's profile (`logs/chief-bridge.log`, 2 MB x 3), once per process.

    Hermes's console output already reaches the app's gateway log; this file keeps the bridge's warnings findable
    when that log has rolled over, and it is what the diagnostics bundle collects.
    """
    from logging.handlers import RotatingFileHandler
    from pathlib import Path

    for handler in logger.handlers:
        if getattr(handler, "_chief_bridge_file", False):
            return None
    try:
        folder = Path(home) / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(folder / "chief-bridge.log", maxBytes=LOG_BYTES, backupCount=LOG_KEEP, encoding="utf-8")
    except OSError as exc:
        logger.warning("chief-dashboard-bridge: no log file (%s)", exc)
        return None
    handler._chief_bridge_file = True  # type: ignore[attr-defined]
    handler.setLevel(logging.INFO)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    try:
        from agent.redact import RedactingFormatter

        handler.setFormatter(_Fallback(RedactingFormatter(fmt), fmt))
    except Exception:
        handler.setFormatter(logging.Formatter(fmt))
    logger.addHandler(handler)
    if logger.level == logging.NOTSET or logger.level > logging.INFO:
        logger.setLevel(logging.INFO)
    return handler


def _register_facts(ctx) -> None:
    """The owner's `CRITICAL_FACTS.md`, read when each of the chief's conversations starts (every process: the
    gateway, scheduled jobs and the terminal). The file is the only copy (second_brain.facts_prompt)."""
    add = getattr(ctx, "register_system_prompt_section", None)
    if add is None:
        logger.warning("chief-dashboard-bridge: this Hermes can't add prompt sections; the critical facts aren't given")
        return
    try:
        from . import second_brain

        add("chief-critical-facts", lambda _info: second_brain.facts_prompt(), max_chars=second_brain.FACTS_PROMPT_MAX)
    except ValueError:
        pass  # already registered in this process
    except Exception:
        logger.warning("chief-dashboard-bridge: critical facts section unavailable", exc_info=True)


def _register_connections(ctx) -> None:
    """The mail guard (read freely, ask before sending) and the "what's connected" prompt section, in every Chief
    process: a scheduled job sending mail must meet the same rule as a chat (connections.py, mail_guard.py)."""
    try:
        from . import mail_guard

        ctx.register_hook("pre_tool_call", mail_guard.pre_tool_call)
    except Exception:
        logger.warning("chief-dashboard-bridge: the mail guard couldn't be registered; mail actions won't ask first", exc_info=True)
    try:
        from . import fleet

        # Validate fleet_mint drafts before asking the owner, then ask on the approval sheet; without this hook those tools refuse.
        ctx.register_hook("pre_tool_call", fleet.pre_tool_call)
        ctx.register_hook("pre_tool_call", fleet.ask_pre_tool_call)
        fleet.guard["active"] = True
    except Exception:
        logger.warning("chief-dashboard-bridge: the fleet approval couldn't be registered; the fleet tools will refuse", exc_info=True)
    try:
        from . import routines

        # A job a bot schedules that sends outside the app or runs a script asks the owner first.
        ctx.register_hook("pre_tool_call", routines.pre_tool_call)
    except Exception:
        logger.warning("chief-dashboard-bridge: the routine approval couldn't be registered", exc_info=True)
    add = getattr(ctx, "register_system_prompt_section", None)
    if add is None:
        return
    try:
        from . import connections

        add("chief-connections", connections.prompt_section, max_chars=connections.PROMPT_MAX)
    except ValueError:
        pass  # already registered in this process
    except Exception:
        logger.warning("chief-dashboard-bridge: connections section unavailable", exc_info=True)


def _register_skill_events(ctx) -> None:
    """Which skill each run loaded, and which version (skill_events.py): Fleet Health's skill-use events."""
    try:
        from . import skill_events

        ctx.register_hook("on_skill_lifecycle", skill_events.on_skill_lifecycle)
    except Exception:
        logger.warning("chief-dashboard-bridge: skill-use events unavailable", exc_info=True)


def _register_worker(ctx) -> None:
    """Worker mode, in a helper's own runs (its kanban jobs, its routines, its terminal): the app's mail and routine
    guards, the Second Brain's read-only guard and the skill-use observer. Nothing else: no prompt sections, no fleet
    tools, no bridge server."""
    try:
        from . import mail_guard

        ctx.register_hook("pre_tool_call", mail_guard.pre_tool_call)
    except Exception:
        logger.warning("chief-dashboard-bridge: the mail guard couldn't be registered in this helper", exc_info=True)
    try:
        from . import routines

        ctx.register_hook("pre_tool_call", routines.pre_tool_call)
    except Exception:
        logger.warning("chief-dashboard-bridge: the routine approval couldn't be registered in this helper", exc_info=True)
    try:
        from . import vault_guard

        # A helper with read access to the Second Brain doesn't write into it (vault_guard.py): its file tools and
        # terminal are blocked there, its code runs read-only, and the owner is asked where code can't be made so.
        ctx.register_hook("pre_tool_call", vault_guard.pre_tool_call)
        ctx.register_hook("pre_tool_call", vault_guard.ask_pre_tool_call)
    except Exception:
        logger.warning("chief-dashboard-bridge: the Second Brain read-only guard couldn't be registered", exc_info=True)
    _register_skill_events(ctx)


def _mode(ctx) -> str:
    try:
        return str(ctx.get_config("mode", "") or "").strip().lower()
    except Exception:
        return ""


def register(ctx):
    global _server
    if _mode(ctx) == "worker":
        _register_worker(ctx)
        return
    _register_facts(ctx)
    _register_connections(ctx)
    _register_skill_events(ctx)
    if not _running_in_gateway():
        logger.info("chief-dashboard-bridge: skip bind outside gateway (pid=%s)", os.getpid())
        return
    with _register_lock:
        if _server is not None:
            # Hermes can rediscover plugins while a gateway is already serving.
            _wire_gateway(ctx, _server)
            return
        _register(ctx)


def _register(ctx):
    global _server
    from . import bridge_token

    # Read once and removed from the environment, so the agent's own commands never inherit it (bridge_token.py).
    token = bridge_token.take(str(ctx.get_config("token", "") or ""))
    port_cfg = ctx.get_config("port", None)
    session_cfg = ctx.get_config("session_key", "")
    if not token:
        logger.error("chief-dashboard-bridge: no token; refusing to bind")
        # The platform still registers: its entry carries who may chat (COMMAND_CENTER_ALLOW_ALL_USERS), and without
        # it Hermes refuses every dashboard message, even those an earlier copy of the plugin is already serving.
        try:
            from .adapter import register_platform

            register_platform(ctx)
        except Exception:
            logger.warning("Command Center platform not registered", exc_info=True)
        return

    try:
        from .data import chief_home

        attach_log_file(chief_home())
    except Exception:  # logging never stops the bridge
        logger.debug("chief-dashboard-bridge: log file setup failed", exc_info=True)

    # Every part of Hermes the bridge relies on, checked in the background; /health reports what's missing.
    from . import hermes_api

    hermes_api.check()

    port = int(port_cfg or os.environ.get("CHIEF_DASHBOARD_PORT") or 7790)
    session_key = str(session_cfg or os.environ.get("CHIEF_DASHBOARD_SESSION_KEY") or "").strip()

    bridge = BridgeServer(
        token=token,
        port=port,
        session_key_override=session_key,
        inject=lambda content, sk: bool(ctx.inject_message(content, role="user", session_key=sk)),
    )

    _wire_gateway(ctx, bridge)

    try:
        from . import local_ai

        local_ai.boot_with_gateway()
    except Exception:
        logger.warning("chief-dashboard-bridge: local models boot unavailable", exc_info=True)

    try:
        from . import terminal_tools

        terminal_tools.warm_with_gateway()
    except Exception:
        logger.warning("chief-dashboard-bridge: terminal tool copies not started", exc_info=True)

    thread = threading.Thread(target=bridge.serve_forever, name="chief-dashboard-bridge", daemon=True)
    thread.start()
    _server = bridge
    this = sys.modules.get(__name__)
    if isinstance(this, types.ModuleType):
        sys.modules[_LIVE_KEY] = this
    logger.info("chief-dashboard-bridge listening on 127.0.0.1:%s", port)


def _wire_gateway(ctx, bridge):
    """Refresh plugin context after rediscovery without opening a second server or reading a token again."""
    bridge.inject = lambda content, sk: bool(ctx.inject_message(content, role="user", session_key=sk))

    def on_discord(native, adapter):
        note_legacy("Discord platform connected")
        bridge.set_discord_bot(native)
        bridge.set_discord_adapter(adapter)

    try:
        ctx.register_platform_handler("discord", on_discord)
    except Exception:
        logger.warning("chief-dashboard-bridge: could not register discord handler", exc_info=True)

    # Attach an already-supported Command Center platform when available.
    # Without this callback the bridge deliberately keeps the Discord binding.
    try:
        from .adapter import register_platform

        register_platform(ctx)
        ctx.register_platform_handler("command_center", lambda native, adapter: bridge.set_command_center_adapter(adapter))
    except Exception:
        logger.warning("Command Center adapter unavailable; using Discord", exc_info=True)

    try:
        from .fleet import TOOLS

        for name, schema, handler, emoji in TOOLS:
            ctx.register_tool(name=name, toolset="fleet", schema=schema, handler=handler, emoji=emoji, description=schema.get("description", ""))
    except Exception:
        logger.warning("chief-dashboard-bridge: fleet tools unavailable", exc_info=True)

    try:
        from . import connections

        schema = connections.TOOL_SCHEMA
        ctx.register_tool(name=schema["name"], toolset="fleet", schema=schema, handler=connections.tool_handler, emoji="🔌", description=schema["description"])
    except Exception:
        logger.warning("chief-dashboard-bridge: connections tool unavailable", exc_info=True)

    try:
        from . import app_look

        schema = app_look.TOOL_SCHEMA
        ctx.register_tool(name=schema["name"], toolset="fleet", schema=schema, handler=app_look.tool_handler, emoji="🎨", description=schema["description"])
    except Exception:
        logger.warning("chief-dashboard-bridge: app look tool unavailable", exc_info=True)


if _earlier is not None:
    # This load is the same plugin again: the serving copy wires Hermes's new context to its running server.
    register = _earlier.register
