#!/usr/bin/env python3
"""helper_results - the chief's pre-run script for "Fleet: helper results" (standard library only).

A helper minted with a role pack reports its scheduled runs to the chief, not straight to the owner: the bridge's
routine relay (routines.py) files each successful run as one JSON item in `<root>/fleet/inbox/`, and sends a failed
run to the owner at once. This script runs before the chief's job:

- no items: prints `{"wakeAgent": false}` as its last line, so Hermes skips the agent (no model call, no message);
- items: prints them (oldest first, at most 20) for the chief to check, and moves them to `inbox/handed/`, which keeps
  the newest 200.

Where: the root is CHIEF_HERMES_ROOT, else the root above HERMES_HOME (a profile home), else the root above this file
when it runs from a profile's scripts/ folder. The copy in the chief's scripts/ folder is installed by the app.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

LIMIT = 20
KEEP_HANDED = 200


def _root() -> Path:
    explicit = os.environ.get("CHIEF_HERMES_ROOT", "").strip()
    if explicit:
        return Path(explicit)
    home = os.environ.get("HERMES_HOME", "").strip()
    if home:
        p = Path(home)
        return p.parent.parent if p.parent.name == "profiles" else p
    here = Path(__file__).resolve()
    if here.parent.name == "scripts" and here.parent.parent.parent.name == "profiles":
        return here.parent.parent.parent.parent
    return Path(os.environ.get("LOCALAPPDATA", "")) / "hermes"


def inbox() -> Path:
    return _root() / "fleet" / "inbox"


def pending() -> list[tuple[Path, dict]]:
    out = []
    folder = inbox()
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(item, dict):
            out.append((path, item))
    out.sort(key=lambda pair: float(pair[1].get("at") or 0))
    return out


def hand_over(paths: list[Path]) -> None:
    handed = inbox() / "handed"
    handed.mkdir(parents=True, exist_ok=True)
    for path in paths:
        try:
            os.replace(path, handed / path.name)
        except OSError:
            pass
    old = sorted(handed.glob("*.json"), key=lambda p: p.stat().st_mtime)
    for path in old[:-KEEP_HANDED] if len(old) > KEEP_HANDED else []:
        try:
            path.unlink()
        except OSError:
            pass


def main() -> int:
    items = pending()[:LIMIT]
    if not items:
        print(json.dumps({"wakeAgent": False}))
        return 0
    lines = [f"{len(items)} scheduled result(s) from your helpers, oldest first:"]
    for _, item in items:
        lines += [
            "",
            f"### {item.get('bot') or item.get('profile')} - {item.get('job') or 'routine'} ({item.get('runFile') or ''})",
            str(item.get("text") or "").strip()[:3000],
        ]
    print("\n".join(lines))
    hand_over([path for path, _ in items])
    return 0


if __name__ == "__main__":
    sys.exit(main())
