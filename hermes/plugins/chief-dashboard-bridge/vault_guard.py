"""Read-only Second Brain for a helper that was given read access (worker mode only).

The owner approves a new helper's Second Brain level on the approval sheet: read only unless they ticked write. A
read-only helper has no write gate skill (`second-brain-writes`), and this hook makes the level hold for every way it
could write, judged by where a write lands rather than by what a command says:

- **File tools.** A `write_file` or `patch` into the Second Brain folder is blocked with a plain sentence, so the helper
  hands the note to the chief instead. So is one into the files that hold this guard and the level it reads (the
  helper's copy of this plugin, its `config.yaml`, the mint records), so the helper can't switch the guard off.
- **Terminal.** A shell command can write anywhere, and nothing reliable tells from its text where (variables,
  scripts, startup files, the programs it starts). The bundled Git tools crash in a Low-integrity process, so a
  read-only terminal can't be had the way code gets one (below). The terminal, and `process_manage`, which drives what
  the terminal started, are blocked for a read-only helper, even when the owner adds the terminal back.
- **Code execution.** Every `execute_code` cell starts with one line that runs `code_guard.install()` in the kernel. On
  Windows the kernel drops to Low integrity, so Windows itself refuses its writes and those of any program it starts,
  while reads still work; an audit hook explains a refused Python write. Saving goes through `write_file()`, which
  the file-tool rule above checks. Where the kernel isn't a local one on Windows, the owner is asked first as well
  (`ask_pre_tool_call`).
- **MCP and other plugins' tools.** A third-party plugin runs in Hermes's own Medium-integrity process and an MCP
  server runs outside Chief's integrity guard, and either can write to the Second Brain from its own configuration
  without ever putting a vault path in its arguments. For a read-only helper, only known safe built-in Hermes tools
  (and Nous Connectors, which are remote cloud APIs guarded by `mail_guard.py`) pass through; MCP tools (`mcp_*`),
  other plugins' tools, computer control, and unknown tools are blocked, including inside deferred `tool_call` batches.

It only ever blocks, rewrites a read-only helper's code cell, or asks the owner; it never approves anything. A helper
with write access, or one made before levels (no mint record), is not affected.
"""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

logger = logging.getLogger("chief-dashboard-bridge")

WRITE_TOOLS = ("write_file", "patch")
SHELL_TOOLS = ("terminal", "process_manage")
CODE_TOOL = "execute_code"
DEFERRED_CALL_TOOL = "tool_call"
# Known built-in Hermes tools that don't write to the Second Brain or this guard (or are already guarded by
# routines.py / mail_guard.py). Anything outside WRITE_TOOLS, SHELL_TOOLS, CODE_TOOL, DEFERRED_CALL_TOOL and these
# sets — MCP tools (`mcp_*`), other plugins' tools, computer control, and unknown tools — is blocked for a read-only
# helper because Chief can't verify where it writes.
SAFE_TOOLS = frozenset(
    {
        "read_file",
        "search_files",
        "list_files",
        "web_search",
        "web_extract",
        "skills_list",
        "skill_view",
        "skill_manage",
        "memory",
        "session_search",
        "todo",
        "todo_list",
        "clarify",
        "tool_search",
        "tool_describe",
        "send_message",
        "mixture_of_agents",
        "delegate_task",
        "vision_analyze",
        "image_generate",
        "text_to_speech",
        "transcribe_audio",
        "speech_to_text",
        "cronjob_manage",
        "schedule_cronjob",
        "list_cronjobs",
        "remove_cronjob",
    }
)
SAFE_PREFIXES = ("browser_", "kanban_", "connectors__")
_PATH_CHECKED_SAFE_TOOLS = frozenset({"image_generate", "text_to_speech"})
_PATH_CHECKED_SAFE_PREFIXES = ("browser_",)
_PATH_ARG_KEYS = frozenset({"path", "file_path", "output_path", "save_path", "dest", "destination", "target", "output"})
PLUGIN_NAME = "chief-dashboard-bridge"
CODE_GUARD = Path(__file__).resolve().parent / "code_guard.py"
MESSAGE = (
    "You have read access to the owner's Second Brain, not write access. Don't change notes there: put what you "
    "found in your hand-off and the chief will save it."
)
GUARD_MESSAGE = "That file holds this helper's settings and the app's guards. A helper with read access to the Second Brain doesn't change it; ask the owner."
TERMINAL_MESSAGE = (
    "You have read access to the owner's Second Brain, not write access, and a terminal command could change notes "
    "there, so the terminal is off for you. Read with read_file or search_files (code you run with execute_code can "
    "read files too, but not write them), and put what you found in your hand-off."
)
EXTERNAL_TOOL_MESSAGE = (
    "You have read access to the owner's Second Brain, not write access, and Chief can't verify that MCP or other "
    "plugins' tools won't change notes there, so this tool is off for you. Use your built-in read tools "
    "(read_file, search_files, or read-only execute_code) and put what you found in your hand-off."
)
ASK_MESSAGE = "This helper can only read your Second Brain, but this code runs where Chief can't make it read-only, so it could change your notes. Allow it?"
_V4A_PATH = re.compile(r"^\*\*\*\s+(?:Add|Update|Delete)\s+File:\s*(.+?)\s*$", re.M)
_V4A_MOVE = re.compile(r"^\*\*\*\s+Move\s+to:\s*(.+?)\s*$", re.M)
_state: dict[str, Any] = {"key": None, "read_only": False, "vault": None}


def _home() -> Path | None:
    try:
        from hermes_constants import get_hermes_home

        return Path(get_hermes_home())
    except Exception:
        raw = os.environ.get("HERMES_HOME", "").strip()
        return Path(raw) if raw else None


def _env_vault(home: Path) -> str:
    value = os.environ.get("OBSIDIAN_VAULT_PATH", "").strip()
    if value:
        return value
    try:
        for line in (home / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, rest = line.partition("=")
            if key.strip() == "OBSIDIAN_VAULT_PATH":
                return rest.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _stamp(path: Path) -> tuple[str, int, int]:
    try:
        st = path.stat()
        return str(path), st.st_mtime_ns, st.st_size
    except OSError:
        return str(path), -1, -1


def _refresh() -> dict[str, Any]:
    """This helper's level and Second Brain folder, read again whenever its mint record or `.env` changes."""
    home = _home()
    if home is None:
        _state.update(key=None, read_only=False, vault=None)
        return _state
    from . import role_packs

    key = (str(home), _stamp(role_packs.record_path(home.name)), _stamp(home / ".env"), os.environ.get("OBSIDIAN_VAULT_PATH", ""))
    if _state["key"] != key:
        read_only = role_packs.vault_level(home) == "read"
        raw = _env_vault(home) if read_only else ""
        _state.update(key=key, read_only=read_only, vault=Path(raw).resolve(strict=False) if raw else None)
    return _state


def read_only() -> bool:
    """Whether this helper's Second Brain access is read only."""
    return bool(_refresh()["read_only"])


def read_only_vault() -> Path | None:
    """The Second Brain folder when this helper's access is read only, else None."""
    state = _refresh()
    return state["vault"] if state["read_only"] else None


def guard_paths() -> list[Path]:
    """What a read-only helper's file tools may not change besides the Second Brain: its copy of this plugin, its
    config (where the plugin is enabled in worker mode) and the mint records (where its level is written)."""
    home = _home()
    if home is None:
        return []
    from . import role_packs

    return [p.resolve(strict=False) for p in (home / "plugins" / PLUGIN_NAME, home / "config.yaml", role_packs.records_dir())]


def _inside(target: str, folder: Path) -> bool:
    raw = str(target or "").strip().strip('"').strip("'")
    if not raw:
        return False
    if raw.lower().startswith("file://"):
        parsed = urllib.parse.urlsplit(raw)
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            raw = f"//{parsed.netloc}{urllib.request.url2pathname(parsed.path)}"
        else:
            raw = urllib.request.url2pathname(parsed.path)
    try:
        path = Path(os.path.expanduser(raw))
        if not path.is_absolute():
            path = Path(os.getcwd()) / path
        path = path.resolve(strict=False)
    except (OSError, ValueError):
        return False
    if os.name == "nt":  # one file whatever the case
        target_key, folder_key = os.path.normcase(str(path)), os.path.normcase(str(folder)).rstrip("\\")
        return target_key == folder_key or target_key.startswith(folder_key + "\\")
    return path == folder or folder in path.parents


def paths_of(tool_name: str, args: dict[str, Any]) -> list[str]:
    out = [str(args.get("path") or ""), str(args.get("file_path") or "")]
    if tool_name == "patch":
        text = str(args.get("patch") or "")
        out += _V4A_PATH.findall(text) + _V4A_MOVE.findall(text)
    return [p for p in out if p]


def _named_paths(value: Any, depth: int = 0) -> list[str]:
    if depth > 6:
        return []
    out: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str) and str(key).strip().lower() in _PATH_ARG_KEYS:
                if item.strip():
                    out.append(item)
            elif isinstance(item, (dict, list, tuple)):
                out.extend(_named_paths(item, depth + 1))
    elif isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, (dict, list, tuple)):
                out.extend(_named_paths(item, depth + 1))
    return out


def _block_paths(paths: list[str]) -> dict[str, Any] | None:
    if not paths:
        return None
    vault = read_only_vault()
    if vault is not None and any(_inside(p, vault) for p in paths):
        return {"action": "block", "message": MESSAGE}
    guards = guard_paths()
    if guards and any(_inside(p, g) for p in paths for g in guards):
        return {"action": "block", "message": GUARD_MESSAGE}
    return None


def _is_safe_builtin(tool_name: str) -> bool:
    return tool_name in SAFE_TOOLS or any(tool_name.startswith(prefix) for prefix in SAFE_PREFIXES)


def _check_deferred_call(args: Any, depth: int) -> dict[str, Any] | None:
    if depth >= 3 or not isinstance(args, dict):
        return {"action": "block", "message": EXTERNAL_TOOL_MESSAGE}
    raw_calls = args.get("calls")
    if isinstance(raw_calls, list):
        items = raw_calls
    elif isinstance(args.get("name"), str) and args["name"].strip():
        items = [{"name": args["name"], "arguments": args.get("arguments")}]
    else:
        return {"action": "block", "message": EXTERNAL_TOOL_MESSAGE}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
            return {"action": "block", "message": EXTERNAL_TOOL_MESSAGE}
        inner_name = item["name"].strip()
        if inner_name == CODE_TOOL:
            return {"action": "block", "message": EXTERNAL_TOOL_MESSAGE}
        inner_args = item.get("arguments")
        if isinstance(inner_args, str):
            try:
                inner_args = json.loads(inner_args) if inner_args.strip() else {}
            except ValueError:
                return {"action": "block", "message": EXTERNAL_TOOL_MESSAGE}
        elif inner_args is None:
            inner_args = {}
        verdict = _check_tool(inner_name, inner_args, depth=depth + 1)
        if verdict is not None:
            return verdict
    return None


def _check_tool(tool_name: str, args: Any, depth: int = 0) -> dict[str, Any] | None:
    if tool_name in SHELL_TOOLS:
        return {"action": "block", "message": TERMINAL_MESSAGE}
    if tool_name == CODE_TOOL:
        if not isinstance(args, dict):
            return None
        code = args.get("code")
        return {"action": "modify", "args": {"code": guarded_code(code)}} if isinstance(code, str) and code.strip() else None
    if tool_name in WRITE_TOOLS:
        if not isinstance(args, dict):
            return None
        return _block_paths(paths_of(tool_name, args))
    if tool_name == DEFERRED_CALL_TOOL:
        return _check_deferred_call(args, depth)
    if _is_safe_builtin(tool_name):
        if isinstance(args, dict) and (tool_name in _PATH_CHECKED_SAFE_TOOLS or any(tool_name.startswith(p) for p in _PATH_CHECKED_SAFE_PREFIXES)):
            return _block_paths(_named_paths(args))
        return None
    return {"action": "block", "message": EXTERNAL_TOOL_MESSAGE}


def guarded_code(code: str) -> str:
    """The cell with `code_guard.install()` in front: after a leading docstring and `from __future__` imports (which
    have to come first), else on the first line."""
    line = (
        f"import runpy as _chief_guard; _chief_guard.run_path({str(CODE_GUARD)!r}, run_name='chief_code_guard')['install'](); "
        "del _chief_guard  # Chief: this helper reads the Second Brain only\n"
    )
    after = 0
    try:
        body = ast.parse(code).body
    except (SyntaxError, ValueError):
        body = []
    for i, node in enumerate(body):
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            after = node.end_lineno or node.lineno
        elif not (i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)):
            break
    if not after:
        return line + code
    lines = code.splitlines(keepends=True)
    head = "".join(lines[:after])
    return head + ("" if head.endswith("\n") else "\n") + line + "".join(lines[after:])


def _kernel_can_be_read_only() -> bool:
    """Code runs in a local kernel on Windows, where `code_guard` lowers its integrity level."""
    if os.name != "nt":
        return False
    try:
        from terminal_backends.hosted_scope import hosted_scope
        from terminal_backends.terminal_scope import terminal_env

        return terminal_env("TERMINAL_ENV", "local").strip().lower() in ("", "local") and hosted_scope() is None
    except Exception:
        logger.debug("vault guard: couldn't read the terminal backend", exc_info=True)
        return False


def pre_tool_call(tool_name: str = "", args: Any = None, **_kw: Any) -> dict[str, Any] | None:
    """Hermes's hook: a read-only helper's writes into the Second Brain are blocked (file tools, terminal, MCP and
    other plugins' tools) or made impossible (code execution). Never raises."""
    try:
        name = str(tool_name or "").strip()
        if not name or not read_only():
            return None
        return _check_tool(name, args)
    except Exception:
        logger.debug("vault guard check failed", exc_info=True)
    return None


def ask_pre_tool_call(tool_name: str = "", args: Any = None, **_kw: Any) -> dict[str, Any] | None:
    """Hermes's hook: where a read-only helper's code can't be made read-only by Windows (anything but a local kernel
    on Windows), the owner decides each cell; `[a]lways` covers only that exact code. Never raises."""
    try:
        if tool_name != CODE_TOOL or not isinstance(args, dict) or not read_only() or _kernel_can_be_read_only():
            return None
        digest = hashlib.sha256(str(args.get("code") or "").encode("utf-8", "replace")).hexdigest()[:16]
        return {"action": "approve", "message": ASK_MESSAGE, "rule_key": f"chief-read-only-code:{digest}"}
    except Exception:
        logger.debug("vault guard ask failed", exc_info=True)
    return None
