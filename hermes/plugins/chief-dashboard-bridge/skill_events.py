"""Which skill each run used, and which version of it (Fleet Health's skill-use events).

Hermes 1.0 announces a skill's lifecycle to plugins (`on_skill_lifecycle`: loaded, patched, edited, created,
archived, restored…). The bridge plugin listens in every Chief process, the chief's and, in worker mode, each
helper's own runs, and appends one line per event to `<learning>/skill-events.jsonl`:

    {"at", "profile", "skill", "action", "provenance", "sha", "task", "session"}

`sha` is the sha-256 of the SKILL.md that the profile in scope resolves for that name at that moment, so the
ledger can say "this run used version N" (it joins the sha to its recorded versions). An observer: it never raises
into Hermes and never blocks a run. The file is rotated at 2 MB (one older copy is kept).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("chief-dashboard-bridge")

FILE = "skill-events.jsonl"
MAX_BYTES = 2 * 1024 * 1024
_lock = threading.Lock()


def path() -> Path:
    from . import learning

    return learning.folder() / FILE


def _profile() -> str:
    try:
        from hermes_constants import get_hermes_home

        return Path(get_hermes_home()).name
    except Exception:
        return Path(os.environ.get("HERMES_HOME") or "").name


def skill_sha(name: str) -> str:
    """The sha-256 of the SKILL.md the profile in scope has under this name ('' when none)."""
    try:
        from agent.skill_utils import get_all_skills_dirs
        from tools.skill_usage import read_skill_name
    except Exception:
        return ""
    for base in get_all_skills_dirs():
        try:
            if not Path(base).is_dir():
                continue
            for skill_md in Path(base).rglob("SKILL.md"):
                if skill_md.parent.name != name and read_skill_name(skill_md, fallback=skill_md.parent.name) != name:
                    continue
                return hashlib.sha256(skill_md.read_bytes()).hexdigest()
        except OSError:
            continue
    return ""


def record(event: dict[str, Any]) -> None:
    target = path()
    line = json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n"
    with _lock:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if target.stat().st_size > MAX_BYTES:
                os.replace(target, target.with_suffix(".jsonl.1"))
        except OSError:
            pass
        with open(target, "a", encoding="utf-8") as out:
            out.write(line)


def on_skill_lifecycle(action: str = "", skill_name: str = "", provenance: str = "", task_id: str = "", session_id: str = "", **_kw: Any) -> None:
    """Hermes's hook (an observer: never raises)."""
    try:
        name = str(skill_name or "").strip()
        if not name:
            return
        record(
            {
                "at": time.time(),
                "profile": _profile(),
                "skill": name,
                "action": str(action or ""),
                "provenance": str(provenance or ""),
                "sha": skill_sha(name) if action in ("loaded", "patched", "edited", "created") else "",
                "task": str(task_id or ""),
                "session": str(session_id or ""),
            }
        )
    except Exception:
        logger.debug("skill event not recorded", exc_info=True)


def read(since: float = 0.0, limit: int = 20_000) -> list[dict[str, Any]]:
    """The recorded events (both files, oldest first), newer than `since`."""
    out: list[dict[str, Any]] = []
    target = path()
    for file in (target.with_suffix(".jsonl.1"), target):
        try:
            lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and float(event.get("at") or 0) > since:
                out.append(event)
    return out[-limit:]
