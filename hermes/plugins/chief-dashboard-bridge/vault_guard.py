"""Read-only Second Brain for a helper that was given read access (worker mode only).

The owner approves a new helper's Second Brain level on the approval sheet: read only unless they ticked write. A
read-only helper has no write gate skill (`second-brain-writes`), and this hook makes the level hold for its file
tools too: a `write_file` or `patch` into the Second Brain folder is blocked with a plain sentence, so the helper
hands the note to the chief instead. It only ever blocks, never asks, so no approval rule changes; a helper with
write access, or one made before levels, is not affected. Shell commands are not parsed (the SOUL's hard
constraints and the missing write skill cover them).
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger("chief-dashboard-bridge")

WRITE_TOOLS = ("write_file", "patch")
MESSAGE = (
    "You have read access to the owner's Second Brain, not write access. Don't change notes there: put what you "
    "found in your hand-off and the chief will save it."
)
_V4A_PATH = re.compile(r"^\*\*\*\s+(?:Add|Update|Delete)\s+File:\s*(.+?)\s*$", re.M)
_state: dict[str, Any] = {"home": None, "vault": None}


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


def read_only_vault() -> Path | None:
    """The Second Brain folder when this helper's access is read only, else None (cached per home)."""
    home = _home()
    if home is None:
        return None
    if _state["home"] != str(home):
        from . import role_packs

        vault = None
        if role_packs.vault_level(home) == "read":
            raw = _env_vault(home)
            vault = Path(raw).resolve(strict=False) if raw else None
        _state.update(home=str(home), vault=vault)
    return _state["vault"]


def _inside(target: str, vault: Path) -> bool:
    raw = str(target or "").strip().strip('"').strip("'")
    if not raw:
        return False
    try:
        path = Path(os.path.expanduser(raw))
        if not path.is_absolute():
            path = Path(os.getcwd()) / path
        path = path.resolve(strict=False)
    except (OSError, ValueError):
        return False
    return path == vault or vault in path.parents


def paths_of(tool_name: str, args: dict[str, Any]) -> list[str]:
    out = [str(args.get("path") or "")]
    if tool_name == "patch":
        out += _V4A_PATH.findall(str(args.get("patch") or ""))
    return [p for p in out if p]


def pre_tool_call(tool_name: str = "", args: Any = None, **_kw: Any) -> dict[str, Any] | None:
    """Hermes's hook: blocks a read-only helper's file writes into the Second Brain. Never raises."""
    try:
        if tool_name not in WRITE_TOOLS or not isinstance(args, dict):
            return None
        vault = read_only_vault()
        if vault is None:
            return None
        if any(_inside(p, vault) for p in paths_of(tool_name, args)):
            return {"action": "block", "message": MESSAGE}
    except Exception:
        logger.debug("vault guard check failed", exc_info=True)
    return None
