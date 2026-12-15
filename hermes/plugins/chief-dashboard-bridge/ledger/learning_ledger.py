#!/usr/bin/env python3
"""learning_ledger - oversight for the team's self-editing skills (Fleet Health).

Hermes' background review patches skills automatically after conversations, with no record of whether
they helped. This tool keeps that record without touching how Hermes works:

  snapshot   record every skill file whose content changed since the last run (read-only on skills); a file
             new to us whose exact content is already recorded for another file was copied in (a new bot gets
             the bundled skill library) and is stored as 'copied', never counted as an edit; a file holding
             exactly what the app recorded writing there (.chief-bundled.json, .chief-generated.json), or
             changed only in the app's versioned install folder, is the app's own write: 'installed', not counted
  report     write report.json / report.md: desk scorecards, skills grouped with churn, size and
             episodes judged before/after, flags for the owner, runtime health, proposals with the
             owner's decisions (decisions.json, written by the dashboard)
  run        snapshot + report (what the 30-minute cron runs; silent on success)
  diff ID [--from M]
             unified diff of change ID against the version before it, or the net change from the
             version before M to ID (same file)
  revert ID [--discard-newer N]
             put back the version before change ID (the current file is backed up first). When the
             file was edited again after ID, the revert would undo those N edits too, so it refuses
             unless N matches the current count of later edits.

Where: the Hermes root is CHIEF_HERMES_ROOT, else the root above HERMES_HOME (a profile home), else the
root above this file when it runs from a profile's scripts/ folder (the app's 30-minute cron job). The
data folder is CHIEF_LEARNING_DIR, else <root>/learning: ledger.db (SQLite), report.json, report.md,
proposals.json (the weekly distill) and decisions.json (the owner's Approve / Dismiss, from the dashboard).
Standard library only. Ported from the owner's original fleet tooling; bundled with the app.

The copy in the chief's scripts/ folder is installed by the app and replaced at every start: an edit there is
lost, and until then Fleet Health's Refresh (the app's bundled copy) and the 30-minute job disagree. Change the
app's source (hermes/plugins/chief-dashboard-bridge/ledger/learning_ledger.py) instead.
"""

from __future__ import annotations

import calendar
import difflib
import hashlib
import json
import os
import re
import sqlite3
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path


def _hermes_root() -> Path:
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


HERMES = _hermes_root()
OUT = Path(os.environ.get("CHIEF_LEARNING_DIR", "").strip() or HERMES / "learning")
DB = OUT / "ledger.db"
KANBAN = HERMES / "kanban.db"
SKIP_PARTS = {".archive", ".curator_backups", "__pycache__", ".git", "node_modules"}
DAY = 86400.0
IMPACT_WINDOW = 14 * DAY
MIN_EVENTS = 3

# --------------------------------------------------------------------------- skills


def skill_roots() -> list[tuple[str, Path]]:
    roots = [("shared", HERMES / "skills")]
    profiles = HERMES / "profiles"
    if profiles.is_dir():
        for p in sorted(profiles.iterdir()):
            if (p / "skills").is_dir():
                roots.append((p.name, p / "skills"))
    return roots


def skill_files() -> list[tuple[str, str, Path]]:
    """(scope, skill name relative to its root, file) for every SKILL.md and references/*.md."""
    out = []
    for scope, root in skill_roots():
        for f in root.rglob("*.md"):
            rel = f.relative_to(root)
            if any(part in SKIP_PARTS or ".bak" in part for part in rel.parts):
                continue
            if f.name != "SKILL.md" and "references" not in rel.parts:
                continue
            skill_dir = rel.parent if f.name == "SKILL.md" else Path(*rel.parts[: rel.parts.index("references")])
            out.append((scope, skill_dir.as_posix(), f))
    return out


def connect() -> sqlite3.Connection:
    OUT.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS versions (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          scope TEXT NOT NULL, skill TEXT NOT NULL, file TEXT NOT NULL,
          sha TEXT, size INTEGER, mtime REAL, seen_at REAL NOT NULL,
          content TEXT, change TEXT NOT NULL, source TEXT
        );
        CREATE INDEX IF NOT EXISTS versions_file ON versions(file, id);
        CREATE INDEX IF NOT EXISTS versions_sha ON versions(sha);
        """
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(versions)")}
    for col in ("added", "removed"):
        if col not in cols:
            conn.execute(f"ALTER TABLE versions ADD COLUMN {col} INTEGER")
    return conn


def latest(conn: sqlite3.Connection, file: str):
    return conn.execute("SELECT * FROM versions WHERE file = ? ORDER BY id DESC LIMIT 1", (file,)).fetchone()


_REVIEW_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ INFO \[([^\]]+)\] agent\.background_review: Background review complete:.*result=([a-z,]+)")


def review_events() -> list[tuple[float, str, str]]:
    """(time, profile, session) of background reviews that changed a skill, from each profile's agent.log."""
    events = []
    for p in (HERMES / "profiles").iterdir() if (HERMES / "profiles").is_dir() else []:
        for log in sorted((p / "logs").glob("agent.log*")):
            try:
                with open(log, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if "background_review" not in line:
                            continue
                        m = _REVIEW_RE.match(line)
                        if m and "skill" in m.group(3):
                            t = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                            events.append((t, p.name, m.group(2)))
            except OSError:
                continue
    return events


def attribute(scope: str, mtime: float, events: list[tuple[float, str, str]]) -> str:
    """Best guess at what changed a file: a background review that finished within a few minutes."""
    near = [e for e in events if -300 <= e[0] - mtime <= 600 and (scope == "shared" or e[1] == scope)]
    if near:
        t, prof, session = min(near, key=lambda e: abs(e[0] - mtime))
        return f"background review ({prof}, {session})"
    return "edited outside background review"


def snapshot() -> int:
    conn = connect()
    try:
        return _snapshot(conn)
    finally:
        conn.close()


def _snapshot(conn: sqlite3.Connection) -> int:
    first_run = conn.execute("SELECT COUNT(*) FROM versions").fetchone()[0] == 0
    events = None
    apps = None
    seen = set()
    changes = 0
    now = time.time()
    with conn:
        for scope, skill, f in skill_files():
            key = str(f)
            seen.add(key)
            try:
                data = f.read_bytes()
                st = f.stat()
            except OSError:
                continue
            sha = hashlib.sha256(data).hexdigest()
            prev = latest(conn, key)
            if prev and prev["sha"] == sha:
                continue
            if apps is None:
                apps = app_records()
            text = data.decode("utf-8", "replace")
            if first_run:
                kind, source = "baseline", "first snapshot"
            elif sha in apps.get(key, ()):
                # Exactly what the app says it wrote there (an update's skills, its Second Brain skills): the app's
                # own write, not an edit. Counting these cried wolf after every update.
                kind, source = "installed", APP_SOURCE
            elif prev is not None and prev["change"] not in ("removed", "dropped") and only_install_folder_changed(prev["content"], text):
                kind, source = "installed", MOVED_SOURCE
            elif (prev is None or prev["change"] in ("removed", "dropped")) and known_content(conn, sha, key):
                # New to us, but the same bytes are already recorded for another file: a copy, not authorship.
                # Minting a bot replicates the whole bundled skill library (one row per file), and counting
                # those as edits invented churn that never happened.
                kind, source = "copied", COPIED_SOURCE
            else:
                kind = "changed" if prev and prev["change"] not in ("removed", "dropped") else "added"
                if events is None:
                    events = review_events()
                source = attribute(scope, st.st_mtime, events)
                changes += 1
            conn.execute(
                "INSERT INTO versions (scope, skill, file, sha, size, mtime, seen_at, content, change, source) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (scope, skill, key, sha, len(data), st.st_mtime, now, text, kind, source),
            )
        for row in conn.execute("SELECT file, scope, skill, change FROM versions v WHERE id = (SELECT MAX(id) FROM versions WHERE file = v.file)").fetchall():
            if row["file"] not in seen and row["change"] not in ("removed", "dropped"):
                # An untouched copy going away (a retired bot's bundled skills) is no more an edit than its arrival.
                copy = row["change"] == "copied"
                conn.execute(
                    "INSERT INTO versions (scope, skill, file, sha, size, mtime, seen_at, content, change, source) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        row["scope"],
                        row["skill"],
                        row["file"],
                        None,
                        0,
                        now,
                        now,
                        None,
                        "dropped" if copy else "removed",
                        "an unedited copy went away (a retired bot, or a skill removed)" if copy else "file gone (archived by the curator or deleted)",
                    ),
                )
                if not copy:
                    changes += 1
        reclassify_copies(conn)
        reclassify_app_writes(conn, apps if apps is not None else app_records())
    return changes


COPIED_SOURCE = "copied in (the same content is already recorded for another file)"


def known_content(conn: sqlite3.Connection, sha: str, file: str) -> bool:
    return conn.execute("SELECT 1 FROM versions WHERE sha = ? AND file != ? LIMIT 1", (sha, file)).fetchone() is not None


def reclassify_copies(conn: sqlite3.Connection) -> int:
    """Rows recorded as 'added' before copies were recognised, whose content was already recorded for another
    file: relabel them 'copied' so their churn flags clear. Idempotent; returns how many were relabelled."""
    cur = conn.execute(
        "UPDATE versions SET change = 'copied', source = ? WHERE change = 'added' AND sha IS NOT NULL AND EXISTS "
        "(SELECT 1 FROM versions o WHERE o.sha = versions.sha AND o.file != versions.file AND o.id < versions.id)",
        (COPIED_SOURCE + "; relabelled",),
    )
    return cur.rowcount or 0


APP_SOURCE = "installed by the app (an update, or its Second Brain skills)"
MOVED_SOURCE = "the app moved to a new version's folder; nothing else changed"
RENDER_SOURCE = "re-rendered by the app with the owner's facts (before 0.1.25); relabelled"
OLD_FACTS_HEADING = "From `CRITICAL_FACTS.md` (kept short; it is loaded into every conversation):"
# The records the app keeps beside the skills it writes: {path under the record's folder: sha256 of what it wrote}.
# .chief-bundled.json: its bundled skills and the Second Brain toolkit (provision.py); .chief-generated.json: the
# skills it renders for the Second Brain (second_brain.py).
APP_RECORDS = (".chief-bundled.json", ".chief-generated.json")
# An installed app's folder is named for its version (ChiefCommandCenter_0.1.24.0_x64__<publisher>), and older
# toolkit skills named that folder, so every update rewrote them.
_INSTALL_FOLDER = re.compile(r"ChiefCommandCenter_\d+(?:\.\d+){3}_[A-Za-z0-9]+__[A-Za-z0-9]+")


def app_records() -> dict[str, set[str]]:
    """file -> the contents (sha256) the app says it wrote there, from its records in every skills folder."""
    out: dict[str, set[str]] = {}
    for _scope, root in skill_roots():
        for name in APP_RECORDS:
            for record in root.rglob(name):
                if any(part in SKIP_PARTS for part in record.relative_to(root).parts):
                    continue
                try:
                    data = json.loads(record.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                for rel, digest in data.items() if isinstance(data, dict) else []:
                    if isinstance(digest, str):
                        out.setdefault(str(record.parent / rel), set()).add(digest)
    return out


def only_install_folder_changed(old: str | None, new: str) -> bool:
    return old is not None and old != new and _INSTALL_FOLDER.sub("", old) == _INSTALL_FOLDER.sub("", new)


def reclassify_app_writes(conn: sqlite3.Connection, apps: dict[str, set[str]]) -> int:
    """Rows recorded as edits before the app's own writes were recognised: a file now holding exactly what the app
    wrote there, or a change that only moved the install folder. Relabelled 'installed' so their churn flags clear.
    Idempotent; returns how many were relabelled."""
    count = 0
    for file, digests in apps.items():
        marks = ",".join("?" * len(digests))
        cur = conn.execute(
            f"UPDATE versions SET change = 'installed', source = ? WHERE file = ? AND change IN ('added','changed') AND sha IN ({marks})",
            (APP_SOURCE + "; relabelled", file, *sorted(digests)),
        )
        count += cur.rowcount or 0
    for row in conn.execute("SELECT * FROM versions WHERE change = 'changed' AND content LIKE '%ChiefCommandCenter\\_%' ESCAPE '\\'").fetchall():
        before = previous_version(conn, row)
        if before is not None and only_install_folder_changed(before["content"], row["content"]):
            conn.execute("UPDATE versions SET change = 'installed', source = ? WHERE id = ?", (MOVED_SOURCE + "; relabelled", row["id"]))
            count += 1
    # The Second Brain skill as the app rendered it before 0.1.25, with the owner's facts copied in: re-rendered
    # whenever they changed (in every bot too), and a hand edit was undone within a minute, so the ledger only ever
    # saw the app's renders. They carry the old template's facts heading, which nothing writes any more.
    cur = conn.execute(
        "UPDATE versions SET change = 'installed', source = ? WHERE change IN ('added','changed') "
        "AND source = 'edited outside background review' AND content LIKE ? AND content LIKE '%author: Chief Command Center%'",
        (RENDER_SOURCE, f"%{OLD_FACTS_HEADING}%"),
    )
    return count + (cur.rowcount or 0)


def previous_version(conn: sqlite3.Connection, row) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM versions WHERE file = ? AND id < ? ORDER BY id DESC LIMIT 1", (row["file"], row["id"])).fetchone()


def diff_text(conn: sqlite3.Connection, row, limit: int | None = None, since=None) -> str:
    before = previous_version(conn, since if since is not None else row)
    a = (before["content"] or "") if before else ""
    b = row["content"] or ""
    lines = list(difflib.unified_diff(a.splitlines(), b.splitlines(), "before", "after", lineterm="", n=2))
    text = "\n".join(lines)
    return text if limit is None or len(text) <= limit else text[:limit] + "\n…"


def later_versions(conn: sqlite3.Connection, row) -> int:
    """Versions of the same file recorded after `row` (edits, removals and reverts)."""
    return conn.execute("SELECT COUNT(*) FROM versions WHERE file = ? AND id > ?", (row["file"], row["id"])).fetchone()[0]


def revert(version_id: int, discard_newer: int = 0, expected_sha: str | None = None) -> str:
    conn = connect()
    try:
        # Record an edit made since the last run first, so it counts as a later edit and is never lost unseen.
        _snapshot(conn)
        return _revert(conn, version_id, discard_newer, expected_sha)
    finally:
        conn.close()


def _revert(conn: sqlite3.Connection, version_id: int, discard_newer: int = 0, expected_sha: str | None = None) -> str:
    row = conn.execute("SELECT * FROM versions WHERE id = ?", (version_id,)).fetchone()
    if not row:
        raise SystemExit(f"no change #{version_id}")
    before = previous_version(conn, row)
    if not before or before["content"] is None:
        raise SystemExit(f"change #{version_id} has no earlier version to go back to")
    newer = later_versions(conn, row)
    # Going back to the version before an older change also throws away every edit after it.
    # Only when the caller saw exactly that many (the dashboard shows the count before the hold).
    if newer != discard_newer:
        edits = "edit" if newer == 1 else "edits"
        raise SystemExit(
            f"change #{version_id} has {newer} later {edits} to this file; reverting it would undo them too (pass --discard-newer {newer} to go ahead)"
        )
    if expected_sha is not None and row["sha"] != expected_sha:
        raise SystemExit("The selected version changed. Refresh before reverting.")
    if hashlib.sha256(before["content"].encode("utf-8")).hexdigest() != before["sha"]:
        raise SystemExit("The previous bytes cannot be verified. Use a reviewed backup.")
    target = Path(row["file"])
    # The database records paths; a tampered one must not make "Revert" write anywhere else.
    resolved = target.resolve(strict=False)
    under = any(root.resolve(strict=False) in resolved.parents for _scope, root in skill_roots())
    if not under or not (resolved.name == "SKILL.md" or (resolved.suffix == ".md" and resolved.parent.name == "references")):
        raise SystemExit(f"change #{version_id} isn't a skill file this tool may write")
    head = latest(conn, row["file"])
    current = target.read_bytes() if target.exists() else None
    expected = None if head["change"] in ("removed", "dropped") else head["sha"]
    if (hashlib.sha256(current).hexdigest() if current is not None else None) != expected:
        raise SystemExit("File changed since the snapshot. Refresh before reverting.")
    stamp = time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns())
    if target.exists():
        backup = target.with_name(f"{target.name}.bak-ledger-{stamp}")
        backup.write_bytes(current)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(f".{target.name}.rollback-{stamp}")
    try:
        with staging.open("xb") as f:
            f.write(before["content"].encode("utf-8"))
        if (target.read_bytes() if target.exists() else None) != current:
            raise SystemExit("Concurrent edit. Refresh before reverting.")
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)
    data = target.read_bytes()
    with conn:
        conn.execute(
            "INSERT INTO versions (scope, skill, file, sha, size, mtime, seen_at, content, change, source) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                row["scope"],
                row["skill"],
                row["file"],
                hashlib.sha256(data).hexdigest(),
                len(data),
                target.stat().st_mtime,
                time.time(),
                before["content"],
                "reverted",
                f"revert of #{version_id}",
            ),
        )
    return f"reverted #{version_id}: {row['scope']}/{row['skill']} is back to the version from {time.strftime('%Y-%m-%d %H:%M', time.localtime(before['seen_at']))}"


# --------------------------------------------------------------------------- desks


def desks() -> list[str]:
    p = HERMES / "profiles"
    return sorted(d.name for d in p.iterdir() if (d / "config.yaml").exists()) if p.is_dir() else []


def skill_users(profiles: list[str]) -> dict[str, list[str]]:
    """Which desks have used each skill, by name, from Hermes' own usage records
    (`profiles/<desk>/skills/.usage.json`: views and uses per skill). A shared skill is judged on these desks'
    cards: judged on the whole team's, every shared skill edited in the same fortnight got the same numbers."""
    users: dict[str, list[str]] = {}
    for desk in profiles:
        try:
            data = json.loads((HERMES / "profiles" / desk / "skills" / ".usage.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        records = data.get("skills", data) if isinstance(data, dict) else {}
        for name, rec in records.items() if isinstance(records, dict) else ():
            if isinstance(rec, dict) and (rec.get("use_count") or rec.get("view_count") or rec.get("last_used_at")):
                users.setdefault(str(name), []).append(desk)
    return users


def memory_fill(profile: str) -> dict:
    home = HERMES / "profiles" / profile
    limits = {"memory": 2200, "user": 1375}
    try:
        cfg = (home / "config.yaml").read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^\s+memory_char_limit:\s*(\d+)", cfg, re.M)
        u = re.search(r"^\s+user_char_limit:\s*(\d+)", cfg, re.M)
        if m:
            limits["memory"] = int(m.group(1))
        if u:
            limits["user"] = int(u.group(1))
    except OSError:
        pass

    def chars(name: str) -> int:
        try:
            return len((home / "memories" / name).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return 0

    return {"memory": chars("MEMORY.md"), "memoryLimit": limits["memory"], "user": chars("USER.md"), "userLimit": limits["user"]}


def kanban_events(conn: sqlite3.Connection, since: float) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT e.kind, e.created_at, COALESCE(r.profile, t.assignee) AS assignee, t.id AS task, t.started_at, t.completed_at "
        "FROM task_events e JOIN tasks t ON t.id = e.task_id "
        "LEFT JOIN task_runs r ON r.task_id=e.task_id AND r.id=e.run_id "
        "WHERE e.kind IN ('completed','crashed','gave_up','spawned') AND e.created_at > ?",
        (since,),
    ).fetchall()


def window_stats(rows: list[sqlite3.Row]) -> dict:
    done = [r for r in rows if r["kind"] == "completed"]
    crashed = sum(1 for r in rows if r["kind"] == "crashed")
    gave_up = sum(1 for r in rows if r["kind"] == "gave_up")
    spawned = sum(1 for r in rows if r["kind"] == "spawned")
    minutes = [(float(r["completed_at"]) - float(r["started_at"])) / 60 for r in done if r["completed_at"] and r["started_at"]]
    attempts = len(done) + crashed + gave_up
    return {
        "done": len(done),
        "crashed": crashed,
        "gaveUp": gave_up,
        "spawned": spawned,
        "medianMinutes": round(statistics.median(minutes), 1) if minutes else None,
        "success": round(len(done) / attempts, 3) if attempts else None,
    }


def scorecards(kconn: sqlite3.Connection | None, now: float) -> list[dict]:
    cards = []
    events = kanban_events(kconn, now - 42 * DAY) if kconn else []
    for desk in desks():
        mine = [r for r in events if r["assignee"] == desk]
        weeks = []
        for w in range(6, 0, -1):
            lo, hi = now - w * 7 * DAY, now - (w - 1) * 7 * DAY
            weeks.append(sum(1 for r in mine if r["kind"] == "completed" and lo <= r["created_at"] < hi))
        last7 = window_stats([r for r in mine if r["created_at"] >= now - 7 * DAY])
        last30 = [r for r in mine if r["created_at"] >= now - 30 * DAY]
        blocked = 0
        if kconn:
            blocked = kconn.execute("SELECT COUNT(*) FROM tasks WHERE assignee = ? AND status = 'blocked'", (desk,)).fetchone()[0]
        cards.append(
            {
                "desk": desk,
                "weeks": weeks,
                "last7": last7,
                "cards30": sum(1 for r in last30 if r["kind"] == "completed"),
                "blocked": blocked,
                "memory": memory_fill(desk),
            }
        )
    return cards


# --------------------------------------------------------------------------- skill use and new helpers

SKILL_EVENTS = "skill-events.jsonl"  # written by the bridge plugin's skill observer (skill_events.py)
NEW_HELPER_DAYS = 60  # a helper is "new" in Fleet Health this long after its birth
IDLE_DAYS = 7  # a new helper with its first job still not done after this many days is flagged
ROLE_SKILL_UNUSED_DAYS = 14  # a role skill never loaded this long after birth is flagged
ROLE_CATEGORY = "helper-role"
REWORK_KINDS = ("changes_requested", "blocked", "gave_up", "crashed")


def skill_event_rows(since: float) -> list[dict]:
    """The skill observer's events since `since` (both files, oldest first)."""
    out = []
    target = OUT / SKILL_EVENTS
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
            if isinstance(event, dict) and isinstance(event.get("at"), (int, float)) and event["at"] > since and event.get("skill"):
                out.append(event)
    return out


def skill_use(conn: sqlite3.Connection, events: list[dict], now: float) -> list[dict]:
    """Which desk loaded which skill, how often, and which recorded version (the SKILL.md's sha joined to the
    ledger's versions): {profile, skill, loads7d, loads30d, lastAt, version, versions}."""
    by: dict[tuple[str, str], dict] = {}
    for e in events:
        if e.get("action") != "loaded":
            continue
        key = (str(e.get("profile") or ""), str(e["skill"]))
        row = by.setdefault(key, {"profile": key[0], "skill": key[1], "loads7d": 0, "loads30d": 0, "lastAt": 0.0, "shas": []})
        at = float(e["at"])
        row["loads30d"] += 1
        row["loads7d"] += 1 if at >= now - 7 * DAY else 0
        if at >= row["lastAt"]:
            row["lastAt"] = at
            row["sha"] = str(e.get("sha") or "")
        if e.get("sha") and e["sha"] not in row["shas"]:
            row["shas"].append(str(e["sha"]))
    out = []
    for row in by.values():
        shas = row.pop("shas")
        ids = []
        for sha in shas:
            hit = conn.execute("SELECT id FROM versions WHERE sha = ? AND file LIKE '%SKILL.md' ORDER BY id DESC LIMIT 1", (sha,)).fetchone()
            if hit:
                ids.append(hit[0])
        hit = conn.execute("SELECT id FROM versions WHERE sha = ? AND file LIKE '%SKILL.md' ORDER BY id DESC LIMIT 1", (row.pop("sha", ""),)).fetchone()
        row["version"] = hit[0] if hit else None
        row["versions"] = sorted(set(ids))
        out.append(row)
    out.sort(key=lambda r: (-r["loads7d"], -r["lastAt"]))
    return out


def mint_records() -> list[dict]:
    """The app's mint records (`<root>/fleet/records/<id>.json`) of helpers still on the team."""
    folder = HERMES / "fleet" / "records"
    out = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("id") == path.stem and (HERMES / "profiles" / path.stem / "config.yaml").is_file():
            out.append(rec)
    return out


def _match_skill_rel(candidates: list[str], name: str) -> str | None:
    if name in candidates:
        return name
    role_rel = f"{ROLE_CATEGORY}/{name}"
    if role_rel in candidates:
        return role_rel
    suffix = f"/{name}"
    return next((c for c in candidates if c.endswith(suffix)), None)


def _skill_rel(profile: str, name: str) -> str | None:
    """The skill's directory relative to `profiles/<profile>/skills` (matching `versions.skill`), or None if absent."""
    clean = str(name or "").strip().strip("/")
    root = HERMES / "profiles" / profile / "skills"
    if not clean or not root.is_dir():
        return None
    rels: list[str] = []
    for f in sorted(root.rglob(f"{clean}/SKILL.md")):
        rel = f.relative_to(root)
        if any(part in SKIP_PARTS or ".bak" in part for part in rel.parts):
            continue
        rels.append(rel.parent.as_posix())
    return _match_skill_rel(rels, clean) if rels else None


def _skill_present(profile: str, name: str) -> bool:
    return _skill_rel(profile, name) is not None


def _record_skill_rel(profile: str, name: str) -> str | None:
    """Relative skill directory recorded at mint in `written.files` (e.g. `skills/helper-role/<name>/SKILL.md`)."""
    try:
        rec = json.loads((HERMES / "fleet" / "records" / f"{profile}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    files = ((rec.get("written") or {}).get("files") or []) if isinstance(rec, dict) else []
    rels: list[str] = []
    for raw in files:
        p = str(raw or "").replace("\\", "/").strip("/")
        if p.startswith("skills/") and p.endswith("/SKILL.md"):
            rels.append(p.removeprefix("skills/").removesuffix("/SKILL.md"))
    return _match_skill_rel(rels, name) if rels else None


def _helper_skill_key(
    desk: str,
    name: str,
    skills: list[dict] | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Canonical `skills[].key` (`<scope>/<skill>`) for a helper's role skill, matching `skills[]` when present."""
    clean = str(name or "").strip().strip("/")
    if not clean:
        return desk
    if skills:
        scoped = [s for s in skills if s.get("scope") == desk and s.get("key") and s.get("skill")]
        matched = _match_skill_rel([str(s["skill"]) for s in scoped], clean)
        if matched:
            hit = next(s for s in scoped if s["skill"] == matched)
            return str(hit["key"])
    rel = _skill_rel(desk, clean)
    if rel:
        return f"{desk}/{rel}"
    if conn is not None:
        try:
            rows = conn.execute("SELECT skill FROM versions WHERE scope = ? ORDER BY id DESC", (desk,)).fetchall()
        except sqlite3.Error:
            rows = []
        matched = _match_skill_rel([str(r[0]) for r in rows], clean)
        if matched:
            return f"{desk}/{matched}"
    rec_rel = _record_skill_rel(desk, clean)
    if rec_rel:
        return f"{desk}/{rec_rel}"
    return f"{desk}/{clean}" if "/" in clean else f"{desk}/{ROLE_CATEGORY}/{clean}"


def new_helpers(kconn: sqlite3.Connection | None, events: list[dict], now: float) -> list[dict]:
    """Each helper born in the last NEW_HELPER_DAYS days: its probation (the first card), days to its first done
    card, rework on its cards, and whether its role skills were loaded, kept and pinned."""
    out = []
    for rec in mint_records():
        born = float(rec.get("mintedAt") or 0)
        if not born or now - born > NEW_HELPER_DAYS * DAY:
            continue
        desk = rec["id"]
        first = (rec.get("firstCard") or {}).get("id") or ""
        status, rework, first_done = "", 0, None
        if kconn:
            try:
                row = kconn.execute("SELECT status FROM tasks WHERE id = ?", (first,)).fetchone() if first else None
                status = row[0] if row else ""
                marks = ",".join("?" for _ in REWORK_KINDS)
                rework = kconn.execute(
                    f"SELECT COUNT(*) FROM task_events e JOIN tasks t ON t.id = e.task_id WHERE t.assignee = ? AND e.kind IN ({marks}) AND e.created_at >= ?",
                    (desk, *REWORK_KINDS, born),
                ).fetchone()[0]
                done = kconn.execute(
                    "SELECT MIN(completed_at) FROM tasks WHERE assignee = ? AND status = 'done' AND completed_at >= ?", (desk, born)
                ).fetchone()[0]
                first_done = round((float(done) - born) / DAY, 1) if done else None
            except sqlite3.Error:
                pass
        first_rework = 0
        if kconn and first:
            try:
                marks = ",".join("?" for _ in REWORK_KINDS)
                first_rework = kconn.execute(f"SELECT COUNT(*) FROM task_events WHERE task_id = ? AND kind IN ({marks})", (first, *REWORK_KINDS)).fetchone()[0]
            except sqlite3.Error:
                pass
        probation = "passed" if status == "done" else ("needs work" if first_rework else "pending")
        loaded = {str(e["skill"]) for e in events if e.get("profile") == desk and e.get("action") == "loaded"}
        role_skills = []
        for name in rec.get("skills") or []:
            role_skills.append(
                {
                    "skill": name,
                    "loaded": name in loaded,
                    "pinned": name in (rec.get("pinned") or []),
                    "present": _skill_present(desk, name),
                }
            )
        out.append(
            {
                "desk": desk,
                "name": rec.get("displayName") or desk,
                "roleType": rec.get("roleType") or "",
                "bornAt": born,
                "days": int((now - born) // DAY),
                "probation": probation,
                "firstCard": first,
                "daysToFirstDone": first_done,
                "rework": rework,
                "roleSkills": role_skills,
                "vault": rec.get("vault") or "none",
                "templateVersion": rec.get("templateVersion"),
            }
        )
    out.sort(key=lambda h: -h["bornAt"])
    return out


def helper_flags(
    helpers: list[dict],
    now: float,
    skills: list[dict] | None = None,
    conn: sqlite3.Connection | None = None,
) -> list[dict]:
    out = []
    for h in helpers:
        if h["probation"] != "passed" and h["days"] >= IDLE_DAYS:
            out.append(
                {
                    "id": f"helper-idle:{h['desk']}:{h['firstCard']}",
                    "subject": f"helper-idle:{h['desk']}",
                    "evidenceAt": None,
                    "kind": "helper",
                    "severity": "warn",
                    "desk": h["desk"],
                    "title": f"{h['name']} hasn't finished its first job in {h['days']} days",
                    "detail": "A new helper should pass its first job in its first week. Ask the chief what's in the way, "
                    "or narrow the job." + (f" It was sent back or stopped {h['rework']} times." if h["rework"] else ""),
                }
            )
        for rs in h["roleSkills"]:
            if not rs["present"]:
                out.append(
                    {
                        "id": f"role-skill-archived:{h['desk']}:{rs['skill']}",
                        "subject": f"role-skill-archived:{h['desk']}:{rs['skill']}",
                        "evidenceAt": None,
                        "kind": "helper",
                        "severity": "warn",
                        "desk": h["desk"],
                        "skill": _helper_skill_key(h["desk"], rs["skill"], skills, conn),
                        "title": f"{h['name']}'s {rs['skill']} skill is gone",
                        "detail": "Its role skill was pinned at birth but isn't in its skills any more. Restore it, or ask the chief why it went.",
                    }
                )
            elif not rs["loaded"] and h["days"] >= ROLE_SKILL_UNUSED_DAYS:
                out.append(
                    {
                        "id": f"role-skill-unused:{h['desk']}:{rs['skill']}",
                        "subject": f"role-skill-unused:{h['desk']}:{rs['skill']}",
                        "evidenceAt": None,
                        "kind": "helper",
                        "severity": "info",
                        "desk": h["desk"],
                        "skill": _helper_skill_key(h["desk"], rs["skill"], skills, conn),
                        "title": f"{h['name']} never loaded {rs['skill']}",
                        "detail": f"In {h['days']} days its own role skill wasn't used once. Its SOUL may not point to it, or the role is wrong.",
                    }
                )
    return out


def recent_changes(conn: sqlite3.Connection, now: float, limit: int = 40) -> list[dict]:
    """The latest changes across all skills, without diffs (`diff ID` / the dashboard fetch them)."""
    rows = conn.execute("SELECT * FROM versions WHERE change IN ('added','changed','removed','reverted') ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        added, removed = line_counts(conn, r)
        before = previous_version(conn, r)
        out.append(
            {
                "id": r["id"],
                "sha": r["sha"],
                "scope": r["scope"],
                "skill": r["skill"],
                "file": Path(r["file"]).name,
                "change": r["change"],
                "at": r["mtime"] or r["seen_at"],
                "source": r["source"],
                "added": added,
                "removed": removed,
                "canRevert": bool(before and before["content"] is not None and r["change"] != "reverted"),
                "newer": later_versions(conn, r),
            }
        )
    return out


# --------------------------------------------------------------------------- oversight (PLAN-2026-09-29)

# Flag thresholds, in one place so they are easy to tune.
HOUR = 3600.0
SAVE_GAP = 10 * 60  # a skill's file changes this close together are one save (one edit)
REWORK_MEMORY = 14 * DAY  # a line an earlier save added this recently, rewritten again, is rework
REWORK_MIN_LINES = 2  # reworked lines that make a save a rework save
REWORK_SAVES = 3  # rework saves in 7 days that flag a skill ...
REWORK_QUIET = 2 * DAY  # ... while the latest is this recent; a run of rework saves breaks after this gap
NEW_SKILL_GRACE = 3 * DAY  # a new skill is still being written: its first days are never rework
ASKED_GRACE = 6 * HOUR  # saves this soon after the owner asked the chief about a skill are the tidy-up they asked for
ACK_EXPIRY = 7 * DAY  # "Looks fine" on a flag with no per-event evidence (a full memory) lasts this long
BLOAT_BYTES = 32_000  # a SKILL.md this large costs every prompt that loads it
GROWTH_RATIO = 1.5  # a skill 50% larger than 14 days ago
GROWTH_MIN_BYTES = 8_000
MEMORY_FULL = 0.95  # a desk's MEMORY.md / USER.md this full
PROPOSAL_STALE_DAYS = 3
EPISODE_GAP = 2 * DAY  # edits closer than this are one episode
EDIT_KINDS = ("added", "changed", "removed")
SKILL_CHANGES_SHOWN = 25
SKILL_EPISODES_SHOWN = 6


def line_counts(conn: sqlite3.Connection, row) -> tuple[int, int]:
    """Lines added / removed by one version, computed once and stored (difflib on 50 KB files is slow)."""
    if row["added"] is not None and row["removed"] is not None:
        return int(row["added"]), int(row["removed"])
    diff = diff_text(conn, row).splitlines()
    added = sum(1 for line in diff if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))
    with conn:
        conn.execute("UPDATE versions SET added = ?, removed = ? WHERE id = ?", (added, removed, row["id"]))
    return added, removed


def quality_stats(rows: list) -> dict:
    """Like window_stats, plus quality = done / (done + gave up): crashes are mostly the machine, not the skill."""
    s = window_stats(rows)
    judged = s["done"] + s["gaveUp"]
    s["quality"] = round(s["done"] / judged, 3) if judged else None
    attempts = judged + s["crashed"]
    s["crashRate"] = round(s["crashed"] / attempts, 3) if attempts else None
    return s


def episode_verdict(events: list, desks_for: list[str], start: float, end: float, now: float) -> dict:
    """Before/after verdict for one episode: 14 days before its first edit vs 14 days after its last, on the cards
    of the desks that use the skill. No such desk: nothing can judge it (never the whole team's cards, which
    move for reasons no single skill explains)."""
    judge_at = end + IMPACT_WINDOW
    if now < judge_at:
        days = int((judge_at - now) / DAY) + 1
        return {"label": "too early", "why": f"judged in {days}d (14 days after the last edit)", "judgeAt": judge_at}
    if not desks_for:
        return {"label": "too little work", "why": "no desk has used this skill, so no cards can judge it", "judgeAt": judge_at}
    mine = [r for r in events if r["assignee"] in desks_for]
    before = quality_stats([r for r in mine if start - IMPACT_WINDOW <= r["created_at"] < start])
    after = quality_stats([r for r in mine if end <= r["created_at"] < end + IMPACT_WINDOW])
    n_b, n_a = before["done"] + before["gaveUp"], after["done"] + after["gaveUp"]
    base = {"judgeAt": judge_at, "before": before, "after": after}
    if n_b < MIN_EVENTS or n_a < MIN_EVENTS:
        return {"label": "too little work", "why": f"{n_b} finished or abandoned cards before, {n_a} after", **base}
    cb, ca = before["crashRate"] or 0, after["crashRate"] or 0
    crashes = before["crashed"] + after["crashed"]
    why = f"quality {round((before['quality'] or 0) * 100)}% → {round((after['quality'] or 0) * 100)}%"
    mb, ma = before["medianMinutes"], after["medianMinutes"]
    if mb and ma:
        why += f", median {mb:g}m → {ma:g}m"
    # A crash spike on either side swamps anything the skill did.
    if crashes >= 3 and max(cb, ca) >= 0.25 and max(cb, ca) >= 2 * max(min(cb, ca), 0.05):
        return {"label": "confounded", "why": f"{why}; crashes {round(cb * 100)}% → {round(ca * 100)}% of attempts swamp the signal", **base}
    dq = (after["quality"] or 0) - (before["quality"] or 0)
    slower = mb and ma and ma > mb * 1.3
    faster = mb and ma and ma < mb * 0.8
    if dq <= -0.10 or (slower and dq <= 0):
        label = "worse"
    elif dq >= 0.10 or (faster and dq >= 0):
        label = "helped"
    else:
        label = "no clear change"
    return {"label": label, "why": why, **base}


def _saves(rows: list) -> list[list]:
    """Group one skill's edits into saves (oldest first): file changes less than SAVE_GAP apart. One review pass or
    one hand edit that touches SKILL.md and two references is one edit, not three."""
    out: list[list] = []
    for r in sorted(rows, key=lambda r: r["seen_at"]):
        if out and r["seen_at"] - out[-1][-1]["seen_at"] <= SAVE_GAP:
            out[-1].append(r)
        else:
            out.append([r])
    return out


def _body(text: str) -> str:
    """A skill file without its YAML front matter: version bumps and metadata aren't rules."""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4 :]
    return text


def _norm(line: str) -> str:
    return " ".join(line.split())


def _quote(line: str, limit: int = 140) -> str:
    """One rewritten line as plain words for a flag: no list marker or bold, cut at a word, and never inside a
    bracket it opened ("… lines (a…" reads as a typo)."""
    text = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", line).replace("**", "").replace("`", "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    opened = max(cut.rfind("("), cut.rfind("["))
    if opened > limit // 2 and opened > max(cut.rfind(")"), cut.rfind("]")):
        cut = cut[:opened]
    return cut.rstrip(" ,;:—-") + "…"


def _rewritten(conn: sqlite3.Connection, files: list[str], save_of: dict[int, float]) -> dict[int, tuple[list[str], set[str]]]:
    """For every edit to these files: the lines it removed or rewrote that an earlier save had added within
    REWORK_MEMORY, and the lines it added ({version id: (rewritten, added)}). `save_of` maps an edit to the start
    of its save, so lines added earlier in the same save never count. Lines the app, a copy or a revert put there
    are old, never someone's recent work. Front matter is left out."""
    out: dict[int, tuple[list[str], set[str]]] = {}
    for f in files:
        prev: list[str] = []
        born: dict[str, float] = {}
        for v in conn.execute("SELECT id, change, content, seen_at FROM versions WHERE file = ? ORDER BY id", (f,)):
            cur = [] if v["change"] in ("removed", "dropped") or v["content"] is None else _body(v["content"]).splitlines()
            removed: list[str] = []
            added: list[str] = []
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, prev, cur, autojunk=False).get_opcodes():
                if tag in ("replace", "delete"):
                    removed += prev[i1:i2]
                if tag in ("replace", "insert"):
                    added += cur[j1:j2]
            t = float(v["seen_at"])
            authored = v["change"] in EDIT_KINDS
            if authored:
                start = save_of.get(v["id"], t)
                recent = [ln for ln in removed if _norm(ln) and start > born.get(_norm(ln), -1e18) >= start - REWORK_MEMORY]
                out[v["id"]] = (recent, {_norm(a) for a in added if _norm(a)})
            for a in added:
                key = _norm(a)
                if key and key not in born:
                    born[key] = save_of.get(v["id"], t) if authored else 0.0
            prev = cur
    return out


def skill_rework(conn: sqlite3.Connection, edits: list, asked_at: list[float], now: float, handling_at: list[float] | None = None) -> dict:
    """Rework for one skill: saves that rewrote lines an earlier save added within two weeks. Growth isn't rework,
    nor is a line moved to another file of the skill in the same save, a new skill's first days, or the tidy-up
    the owner asked for. Flagged at REWORK_SAVES in 7 days while the latest is within REWORK_QUIET."""
    groups = _saves(edits)
    save_of = {r["id"]: float(g[0]["seen_at"]) for g in groups for r in g}
    files = sorted({r["file"] for r in edits})
    first = edits and conn.execute(f"SELECT MIN(seen_at) FROM versions WHERE file IN ({','.join('?' * len(files))})", files).fetchone()[0]
    lines = _rewritten(conn, files, save_of) if edits else {}
    saves = []
    for group in groups:
        at = float(group[0]["seen_at"])
        added = set().union(*(lines.get(r["id"], ([], set()))[1] for r in group))
        rewritten = [ln for r in group for ln in lines.get(r["id"], ([], set()))[0] if _norm(ln) not in added]
        requested = any(a <= at <= a + ASKED_GRACE for a in asked_at)
        # Any other skill the chief edits while answering a Fleet Health request (its own flag-handling skill,
        # above all) is part of that answer too: counting it flagged the skill that handles flags.
        handling = not requested and any(a <= at <= a + ASKED_GRACE for a in handling_at or [])
        telling = [_quote(ln) for ln in rewritten if len(_norm(ln)) >= 12] or [_quote(ln) for ln in rewritten]
        saves.append(
            {
                "id": group[0]["id"],
                "ids": [r["id"] for r in group],
                "at": at,
                "lines": len(rewritten),
                "example": telling[0] if telling else "",
                "requested": requested,
                "handling": handling,
                "rework": len(rewritten) >= REWORK_MIN_LINES and not requested and not handling and at >= float(first or at) + NEW_SKILL_GRACE,
            }
        )
    rework = [s for s in saves if s["rework"]]
    # The current run: rework saves with no gap longer than REWORK_QUIET. Its first save names the flag, so a run
    # that goes on keeps one id (the phone hears about it once, not once a week).
    run: list[dict] = []
    for s in rework:
        run = run + [s] if run and s["at"] - run[-1]["at"] <= REWORK_QUIET else [s]
    week = [s for s in rework if s["at"] >= now - 7 * DAY]
    return {
        "saves7d": sum(1 for s in saves if s["at"] >= now - 7 * DAY),
        "saves": len(saves),
        "reworkSaves": [{k: s[k] for k in ("id", "at", "lines", "example")} for s in reversed(week)],
        "requestedIds": [i for s in saves if s["requested"] for i in s["ids"]],
        "handlingIds": [i for s in saves if s["handling"] for i in s["ids"]],
        "reworkIds": {s["ids"][0]: s["lines"] for s in rework},
        "flagged": len(week) >= REWORK_SAVES and bool(run) and now - run[-1]["at"] <= REWORK_QUIET,
        "runId": run[0]["id"] if run else None,
        "lastAt": rework[-1]["at"] if rework else None,
    }


def _episodes(rows: list) -> list[list]:
    """Group a skill's edits into episodes (oldest first): runs with gaps shorter than EPISODE_GAP."""
    out: list[list] = []
    for r in sorted(rows, key=lambda r: r["mtime"] or r["seen_at"]):
        t = r["mtime"] or r["seen_at"]
        if out and t - (out[-1][-1]["mtime"] or out[-1][-1]["seen_at"]) <= EPISODE_GAP:
            out[-1].append(r)
        else:
            out.append([r])
    return out


def _sources(edits: list) -> dict[str, int]:
    """Saves by the background review, and saves outside it (by hand, by the chief, by another tool)."""
    saves = _saves(edits)
    review = sum(1 for g in saves if any(str(r["source"] or "").startswith("background review") for r in g))
    return {"review": review, "outside": len(saves) - review}


def skills_summary(conn: sqlite3.Connection, kconn: sqlite3.Connection | None, now: float, asked: dict[str, list[float]] | None = None) -> list[dict]:
    """Every skill edited in the last 30 days: edits (saves), rework, size trend, episodes with verdicts, recent
    changes. `asked` holds when the owner asked the chief about each skill (its tidy-up isn't rework)."""
    asked = asked or {}
    every_ask = sorted(t for times in asked.values() for t in times)
    since = now - 30 * DAY
    rows = conn.execute("SELECT * FROM versions WHERE change IN ('added','changed','removed','reverted') AND seen_at >= ? ORDER BY id ASC", (since,)).fetchall()
    events = kanban_events(kconn, since - 2 * IMPACT_WINDOW) if kconn else []
    all_desks = desks()
    users = skill_users(all_desks)
    by_skill: dict[tuple[str, str], list] = {}
    for r in rows:
        by_skill.setdefault((r["scope"], r["skill"]), []).append(r)
    out = []
    for (scope, skill), items in by_skill.items():
        edits = [r for r in items if r["change"] in EDIT_KINDS]
        rework = skill_rework(conn, edits, asked.get(f"{scope}/{skill}", []), now, every_ask)
        requested = set(rework.pop("requestedIds"))
        handling = set(rework.pop("handlingIds"))
        rewrote = rework.pop("reworkIds")
        files = sorted({r["file"] for r in items})
        size_now = size_then = 0
        known_then = True
        for f in files:
            cur = latest(conn, f)
            size_now += int(cur["size"] or 0) if cur and cur["change"] != "removed" else 0
            old = conn.execute("SELECT size, change FROM versions WHERE file = ? AND seen_at <= ? ORDER BY id DESC LIMIT 1", (f, now - 14 * DAY)).fetchone()
            if old is None:
                known_then = False
            else:
                size_then += int(old["size"] or 0) if old["change"] != "removed" else 0
        # A desk's own skill is judged on that desk's cards; a shared one on the desks that have used it.
        desks_for = [scope] if scope in all_desks else users.get(skill.split("/")[-1], [])
        episodes = []
        for group in reversed(_episodes(edits)):
            start, end = group[0]["mtime"] or group[0]["seen_at"], group[-1]["mtime"] or group[-1]["seen_at"]
            episodes.append(
                {
                    "id": f"ep{group[0]['id']}",
                    "start": start,
                    "end": end,
                    "edits": len(_saves(group)),
                    "firstId": group[0]["id"],
                    "lastId": group[-1]["id"],
                    "verdict": episode_verdict(events, desks_for, start, end, now),
                    "judgedOn": desks_for,
                }
            )
        episode_of = {r["id"]: f"ep{g[0]['id']}" for g in _episodes(edits) for r in g}
        changes = []
        for r in reversed(items[-SKILL_CHANGES_SHOWN:]):
            added, removed = line_counts(conn, r)
            before = previous_version(conn, r)
            changes.append(
                {
                    "id": r["id"],
                    "sha": r["sha"],
                    "file": Path(r["file"]).name,
                    "change": r["change"],
                    "at": r["mtime"] or r["seen_at"],
                    "source": r["source"],
                    "added": added,
                    "removed": removed,
                    "canRevert": bool(before and before["content"] is not None and r["change"] != "reverted"),
                    "newer": later_versions(conn, r),
                    "episode": episode_of.get(r["id"]),
                    **({"requested": True} if r["id"] in requested else {}),
                    **({"handling": True} if r["id"] in handling else {}),
                    **({"rewrote": rewrote[r["id"]]} if r["id"] in rewrote else {}),
                }
            )
        seen = [float(g[0]["seen_at"]) for g in _saves(edits)]  # one per save
        out.append(
            {
                "key": f"{scope}/{skill}",
                "scope": scope,
                "skill": skill,
                "name": skill.split("/")[-1],
                "files": len(files),
                "edits48h": sum(1 for t in seen if t >= now - 2 * DAY),
                "edits7d": sum(1 for t in seen if t >= now - 7 * DAY),
                "edits30d": len(seen),
                "size": size_now,
                "size14d": size_then if known_then else None,
                "skillMdSize": max((int((latest(conn, f) or {"size": 0})["size"] or 0) for f in files if f.endswith("SKILL.md")), default=0),
                "lastAt": max((r["mtime"] or r["seen_at"]) for r in items),
                "sources": _sources(edits),
                "sources7d": _sources([r for r in edits if r["seen_at"] >= now - 7 * DAY]),
                "episodes": episodes[:SKILL_EPISODES_SHOWN],
                "changes": changes,
                "rework": rework,
            }
        )
    out.sort(key=lambda s: (-s["edits7d"], -s["lastAt"]))
    return out


def decisions() -> dict[str, dict]:
    """The owner's proposal decisions, written by the dashboard (/api/fleet/decide): {id: {decision, at}}."""
    try:
        data = json.loads((OUT / "decisions.json").read_text(encoding="utf-8"))
        items = data.get("items") if isinstance(data, dict) else None
        return {str(k): v for k, v in (items or {}).items() if isinstance(v, dict) and v.get("decision") in ("approve", "dismiss")}
    except (OSError, ValueError):
        return {}


def proposal_date(p: dict) -> float | None:
    m = re.match(r"(\d{8})", str(p.get("id") or ""))
    if not m:
        return None
    try:
        return time.mktime(time.strptime(m.group(1), "%Y%m%d"))
    except ValueError:
        return None


def proposal_hash(p: dict) -> str | None:
    """SHA-256 of a proposal's reviewed fields; matches apps/web/lib/server/fleet.ts proposalDigest."""
    fields = [p.get(k) for k in ("id", "kind", "target", "change")] + [
        "" if p.get("scope") is None else p.get("scope"),
        "" if p.get("why") is None else p.get("why"),
    ]
    if not all(isinstance(field, str) for field in fields):
        return None
    body = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def decided_proposals(conn: sqlite3.Connection, now: float) -> list[dict]:
    """Keep the decision, a later edit and a reviewed adoption distinct."""
    made = decisions()
    targets = conn.execute("SELECT DISTINCT scope, skill FROM versions").fetchall()
    out = []
    pending = proposals()
    ids = [str(p["id"]) for p in pending]
    for p in pending:
        item = {k: p[k] for k in ("id", "target", "kind", "change", "scope", "why") if k in p}
        item.update(status="open", date=proposal_date(p))
        d = made.get(str(p["id"]))
        if d:
            digest = proposal_hash(p)
            if digest is None or ids.count(str(p["id"])) != 1 or d.get("proposalHash") != digest:
                item["decisionConflict"] = True
                d = None
        if d:
            item.update(decision=d["decision"], decidedAt=d.get("at"), proposalHash=d["proposalHash"])
            if d["decision"] == "dismiss":
                item["status"] = "dismissed"
            else:
                item["status"] = "sent to the chief"
                # An unqualified basename may match a different nested skill
                # tomorrow. Bind to the producer's two exact fields only.
                hits = [(s, k) for s, k in targets if p.get("kind") == "skill" and p.get("scope") == s and p.get("target") == k]
                if p.get("kind") == "template":
                    # A lesson about how bots are set up lands in the chief's fleet-builder skill (its SOUL template).
                    hits = [(s, k) for s, k in targets if s == "chief" and k.split("/")[-1] == "fleet-builder"]
                when = d.get("at")
                if len(hits) == 1 and type(when) in (int, float) and 0 < when <= now:
                    found = conn.execute(
                        "SELECT id, seen_at FROM versions WHERE scope=? AND skill=? "
                        "AND change IN ('added','changed') AND seen_at>? AND seen_at<=? "
                        "AND mtime>? AND mtime<=? ORDER BY seen_at,id LIMIT 1",
                        (*hits[0], when, now, when, now),
                    ).fetchone()
                    if found:
                        item.update(editObservedAt=found[1], editVersion=found[0])
        out.append(item)
    return out


def flag_acks() -> dict:
    """What the owner did about flags, written by the dashboard (/api/fleet/flag) to flag-acks.json:
    `items` {subject: {action: "fine" | "asked", at}} hides a flag until something new happens; `asked`
    {skill key: [times]} is when the owner asked the chief about a skill (its tidy-up isn't rework)."""
    try:
        data = json.loads((OUT / "flag-acks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": {}, "asked": {}}
    items = data.get("items") if isinstance(data, dict) else None
    asked = data.get("asked") if isinstance(data, dict) else None
    return {
        "items": {str(k): v for k, v in (items or {}).items() if isinstance(v, dict) and v.get("action") in ("fine", "asked")},
        "asked": {str(k): [float(t) for t in v if isinstance(t, (int, float))] for k, v in (asked or {}).items() if isinstance(v, list)},
    }


def acknowledged(flag: dict, ack: dict | None, now: float) -> bool:
    """A flag the owner looked at stays hidden until something new happens: evidence newer than the
    acknowledgement, or ACK_EXPIRY for a flag without per-event evidence."""
    if not ack:
        return False
    at = float(ack.get("at") or 0)
    evidence = flag.get("evidenceAt")
    return now - at < ACK_EXPIRY if evidence is None else float(evidence) <= at


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else "no desk"


def _label(s: dict) -> str:
    return f"{s['name']} ({'shared' if s['scope'] == 'shared' else s['scope']})"


def _ago(seconds: float) -> str:
    hours = seconds / HOUR
    if hours < 1:
        return "within the hour"
    if hours < 36:
        return f"{int(hours)} {'hour' if int(hours) == 1 else 'hours'} ago"
    return f"{int(round(hours / 24))} days ago"


def flags(
    skills: list[dict],
    desk_cards: list[dict],
    props: list[dict],
    now: float,
    acks: dict | None = None,
    helpers: list[dict] | None = None,
    conn: sqlite3.Connection | None = None,
) -> tuple[list[dict], list[dict]]:
    """What needs the owner's eyes, and what they already looked at: (shown, hidden).

    Each flag has a stable id (the bridge pushes each id to the phone once), a `subject` the owner's
    acknowledgement is filed under, and `evidenceAt`, the newest event behind it: a flag the owner marked
    fine or asked the chief about stays hidden until newer evidence arrives."""
    items = (acks or {}).get("items") or {}
    out = []
    for s in skills:
        label = _label(s)
        rw = s.get("rework") or {}
        if rw.get("flagged"):
            saves = rw["reworkSaves"]
            example = next((x["example"] for x in saves if x.get("example")), "")
            count = f"All {len(saves)} of its edits" if len(saves) >= rw["saves7d"] else f"{len(saves)} of its {rw['saves7d']} edits"
            out.append(
                {
                    "id": f"churn:{s['key']}:{rw['runId']}",
                    "subject": f"churn:{s['key']}",
                    "evidenceAt": rw["lastAt"],
                    "kind": "churn",
                    "severity": "warn",
                    "skill": s["key"],
                    "title": f"{label} keeps rewriting its own rules",
                    "detail": (
                        f"{count} in 7 days rewrote lines an earlier edit had added, the latest {_ago(now - rw['lastAt'])}"
                        + (f". One of them: “{example}”" if example else "")
                        + ". Rework like this usually means two versions of a rule are competing."
                    ),
                }
            )
        if s["skillMdSize"] >= BLOAT_BYTES:
            out.append(
                {
                    "id": f"bloat:{s['key']}:{s['skillMdSize'] // 16_000}",
                    "subject": f"bloat:{s['key']}",
                    "evidenceAt": s["lastAt"],
                    "kind": "bloat",
                    "severity": "warn",
                    "skill": s["key"],
                    "title": f"{label} SKILL.md is {round(s['skillMdSize'] / 1000)} KB",
                    "detail": "Every prompt that loads it pays for it. Move history and case notes into references/.",
                }
            )
        elif s["size14d"] and s["size"] >= GROWTH_MIN_BYTES and s["size"] >= s["size14d"] * GROWTH_RATIO:
            out.append(
                {
                    "id": f"growth:{s['key']}:{s['size'] // 8_000}",
                    "subject": f"growth:{s['key']}",
                    "evidenceAt": s["lastAt"],
                    "kind": "bloat",
                    "severity": "warn",
                    "skill": s["key"],
                    "title": f"{label} grew {round((s['size'] / s['size14d'] - 1) * 100)}% in 14 days",
                    "detail": f"{round(s['size14d'] / 1000)} KB → {round(s['size'] / 1000)} KB.",
                }
            )
        for ep in s["episodes"]:
            if ep["verdict"]["label"] == "worse":
                out.append(
                    {
                        "id": f"worse:{s['key']}:{ep['id']}",
                        "subject": f"worse:{s['key']}:{ep['id']}",
                        "evidenceAt": ep["end"],
                        "kind": "worse",
                        "severity": "danger",
                        "skill": s["key"],
                        "title": f"{label} needs a check after {ep['edits']} {'edit' if ep['edits'] == 1 else 'edits'}",
                        "detail": (f"On {_and(ep['judgedOn'])}'s cards: " if s["scope"] == "shared" else "") + (ep["verdict"].get("why") or ""),
                    }
                )
    for d in desk_cards:
        m = d["memory"]
        for which, used, limit in (("memory", m["memory"], m["memoryLimit"]), ("user", m["user"], m["userLimit"])):
            if limit and used / limit >= MEMORY_FULL:
                out.append(
                    {
                        "id": f"memory:{d['desk']}:{which}",
                        "subject": f"memory:{d['desk']}:{which}",
                        "evidenceAt": None,
                        "kind": "memory",
                        "severity": "warn",
                        "desk": d["desk"],
                        "title": f"{d['desk']}'s {'memory' if which == 'memory' else 'user profile'} is {round(used / limit * 100)}% full",
                        "detail": f"{used} of {limit} characters. New lessons will push old ones out.",
                    }
                )
    for p in props:
        if p["status"] == "open" and p.get("date") and now - p["date"] >= PROPOSAL_STALE_DAYS * DAY:
            out.append(
                {
                    "id": f"proposal:{p['id']}",
                    "subject": f"proposal:{p['id']}",
                    "evidenceAt": None,
                    "kind": "proposal",
                    "severity": "info",
                    "proposal": p["id"],
                    "title": f"Proposal waiting {int((now - p['date']) / DAY)} days: {p.get('target') or p['id']}",
                    "detail": str(p.get("change") or "")[:200],
                }
            )
    out += helper_flags(helpers or [], now, skills, conn)
    rank = {"danger": 0, "warn": 1, "info": 2}
    out.sort(key=lambda f: rank.get(f["severity"], 3))
    shown, hidden = [], []
    for f in out:
        ack = items.get(f["subject"])
        if acknowledged(f, ack, now):
            hidden.append({**f, "ack": {"action": ack["action"], "at": float(ack.get("at") or 0)}})
        else:
            shown.append(f)
    return shown, hidden


# --------------------------------------------------------------------------- runtime


# Only the app's own processes count: Python and Hermes (the gateway, bots, tools), Node (the dashboard)
# and the app itself. Other programs' crashes on the PC are none of Fleet Health's business.
RUNTIME_APPS = re.compile(r"^(pythonw?[\d.]*|hermes[\w-]*|node|chief command center|electron)\.exe$", re.I)


def crashes(days: int = 7) -> list[dict]:
    """Application Error events (native crashes) of the app's own processes, from the Windows event log."""
    query = f"*[System[Provider[@Name='Application Error'] and TimeCreated[timediff(@SystemTime) <= {days * 86400000}]]]"
    try:
        raw = subprocess.run(
            ["wevtutil", "qe", "Application", f"/q:{query}", "/f:xml", "/c:500"], capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace"
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    ns = {"e": "http://schemas.microsoft.com/win/2004/08/events/event"}
    for chunk in re.findall(r"<Event .*?</Event>", raw, re.S):
        try:
            ev = ET.fromstring(chunk)
        except ET.ParseError:
            continue
        data = [d.text or "" for d in ev.findall(".//e:EventData/e:Data", ns)]
        created = ev.find(".//e:TimeCreated", ns)
        stamp = created.get("SystemTime", "") if created is not None else ""
        try:
            t = calendar.timegm(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))  # event times are UTC
        except ValueError:
            continue
        if len(data) > 7 and RUNTIME_APPS.match(data[0].strip()):
            out.append({"at": t, "app": data[0], "module": data[3], "code": data[6]})
    return out


def compactions_today() -> int:
    db = HERMES / "profiles" / "chief" / "state.db"
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        start = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        n = conn.execute("SELECT COUNT(*) FROM messages WHERE content LIKE '[CONTEXT COMPACTION%' AND CAST(timestamp AS REAL) >= ?", (start,)).fetchone()[0]
        conn.close()
        return int(n)
    except sqlite3.Error:
        return 0


def last_run(name_part: str) -> dict | None:
    try:
        data = json.loads((HERMES / "profiles" / "chief" / "cron" / "jobs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    for j in jobs:
        if name_part.lower() in (j.get("name") or "").lower():
            return {"name": j.get("name"), "lastRunAt": j.get("last_run_at"), "lastStatus": j.get("last_status"), "enabled": j.get("enabled")}
    return None


def curator_last() -> dict | None:
    root = HERMES / "profiles" / "chief" / "logs" / "curator"
    runs = sorted(root.glob("*/run.json")) if root.is_dir() else []
    if not runs:
        return None
    try:
        run = json.loads(runs[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        run = {}
    return {"at": runs[-1].parent.name, "checked": run.get("checked") or run.get("auto", {}).get("checked"), "archived": run.get("archived")}


def runtime(now: float) -> dict:
    events = crashes(7)
    day = [e for e in events if e["at"] >= now - DAY]
    groups: dict[str, int] = {}
    for e in events:
        k = f"{e['app']} · {e['module']} · {e['code']}"
        groups[k] = groups.get(k, 0) + 1
    return {
        "crashes24h": len(day),
        "crashes7d": len(events),
        "crashGroups": sorted(({"key": k, "count": v} for k, v in groups.items()), key=lambda g: -g["count"])[:6],
        "lastCrashAt": max((e["at"] for e in events), default=None),
        "compactionsToday": compactions_today(),
        "curator": curator_last(),
        "distill": last_run("lessons distill"),
        "rosterReview": last_run("roster review"),
    }


# --------------------------------------------------------------------------- report


def proposals() -> list[dict]:
    try:
        data = json.loads((OUT / "proposals.json").read_text(encoding="utf-8"))
        items = data.get("items", []) if isinstance(data, dict) else data
        return [i for i in items if isinstance(i, dict) and i.get("id")]
    except (OSError, ValueError):
        return []


def report() -> dict:
    now = time.time()
    conn = connect()
    kconn = None
    try:
        kconn = sqlite3.connect(f"file:{KANBAN}?mode=ro", uri=True)
        kconn.row_factory = sqlite3.Row
    except sqlite3.Error:
        kconn = None
    try:
        data = _collect(conn, kconn, now)
    finally:
        conn.close()
        if kconn:
            kconn.close()
    tmp = OUT / "report.json.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT / "report.json")
    (OUT / "report.md").write_text(markdown(data), encoding="utf-8")
    return data


def _collect(conn: sqlite3.Connection, kconn: sqlite3.Connection | None, now: float) -> dict:
    desk_cards = scorecards(kconn, now)
    acks = flag_acks()
    skills = skills_summary(conn, kconn, now, acks["asked"])
    props = decided_proposals(conn, now)
    events = skill_event_rows(now - 30 * DAY)
    helpers = new_helpers(kconn, events, now)
    shown, hidden = flags(skills, desk_cards, props, now, acks, helpers, conn)
    return {
        "generatedAt": now,
        "desks": desk_cards,
        "skills": skills,
        "skillUse": skill_use(conn, events, now),
        "newHelpers": helpers,
        "changes": recent_changes(conn, now),
        "changes7d": conn.execute("SELECT COUNT(*) FROM versions WHERE change IN ('added','changed') AND seen_at >= ?", (now - 7 * DAY,)).fetchone()[0],
        "runtime": runtime(now),
        "proposals": props,
        "flags": shown,
        "hiddenFlags": hidden,
        "thresholds": {
            "saveGapMinutes": int(SAVE_GAP / 60),
            "reworkSaves": REWORK_SAVES,
            "reworkMinLines": REWORK_MIN_LINES,
            "reworkMemoryDays": int(REWORK_MEMORY / DAY),
            "reworkQuietHours": int(REWORK_QUIET / HOUR),
            "newSkillGraceDays": int(NEW_SKILL_GRACE / DAY),
            "askedGraceHours": int(ASKED_GRACE / HOUR),
            "bloatBytes": BLOAT_BYTES,
            "growthRatio": GROWTH_RATIO,
            "memoryFull": MEMORY_FULL,
            "proposalStaleDays": PROPOSAL_STALE_DAYS,
            "episodeGapHours": int(EPISODE_GAP / 3600),
            "newHelperDays": NEW_HELPER_DAYS,
            "helperIdleDays": IDLE_DAYS,
            "roleSkillUnusedDays": ROLE_SKILL_UNUSED_DAYS,
        },
    }


def markdown(data: dict) -> str:
    lines = [f"# Fleet learning report — {time.strftime('%Y-%m-%d %H:%M', time.localtime(data['generatedAt']))}", ""]
    lines.append("## Desk scorecards (last 7 days)")
    lines.append("| Desk | Done | Crashed | Gave up | Median min | Success | Cards 30d | Blocked | Memory |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for d in data["desks"]:
        s = d["last7"]
        m = d["memory"]
        mem = f"{m['memory']}/{m['memoryLimit']}"
        succ = f"{round(s['success'] * 100)}%" if s["success"] is not None else "–"
        lines.append(
            f"| {d['desk']} | {s['done']} | {s['crashed']} | {s['gaveUp']} | {s['medianMinutes'] or '–'} | {succ} | {d['cards30']} | {d['blocked']} | {mem} |"
        )
    lines += ["", f"## Flags ({len(data['flags'])})"]
    for f in data["flags"]:
        lines.append(f"- [{f['severity']}] {f['title']} — {f['detail']}")
    for f in data.get("hiddenFlags") or []:
        lines.append(f"- [hidden: {'asked the chief' if f['ack']['action'] == 'asked' else 'marked fine'}] {f['title']}")
    lines += ["", f"## Skills changed ({data['changes7d']} file changes in the last 7 days; edits are saves; most active first)"]
    lines.append("| Skill | 48h | 7d | 30d | Rework 7d | Size | Latest episode |")
    lines.append("|---|---|---|---|---|---|---|")
    for s in data["skills"][:20]:
        ep = s["episodes"][0] if s["episodes"] else None
        verdict = f"{ep['edits']} edits: {ep['verdict']['label']}" if ep else "–"
        rework = len((s.get("rework") or {}).get("reworkSaves") or [])
        lines.append(f"| {s['key']} | {s['edits48h']} | {s['edits7d']} | {s['edits30d']} | {rework} | {round(s['size'] / 1000, 1)} KB | {verdict} |")
    helpers = data.get("newHelpers") or []
    if helpers:
        lines += [
            "",
            "## New helpers",
            "| Helper | Role | Days | First job | Days to first done | Rework | Role skills loaded |",
            "|---|---|---|---|---|---|---|",
        ]
        for h in helpers:
            loaded = sum(1 for r in h["roleSkills"] if r["loaded"])
            lines.append(
                f"| {h['desk']} | {h['roleType']} | {h['days']} | {h['probation']} | {h['daysToFirstDone'] if h['daysToFirstDone'] is not None else '–'} | {h['rework']} | {loaded}/{len(h['roleSkills'])} |"
            )
    rt = data["runtime"]
    lines += ["", "## Runtime", f"- Native crashes: {rt['crashes24h']} in 24h, {rt['crashes7d']} in 7d"]
    for g in rt["crashGroups"]:
        lines.append(f"  - {g['count']}× {g['key']}")
    lines.append(f"- Context compactions today (the chief): {rt['compactionsToday']}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    # Skills are full of arrows and dashes; a Windows child process defaults stdout to cp1252.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    cmd = argv[1] if len(argv) > 1 else "run"
    if cmd == "snapshot":
        print(snapshot())
    elif cmd == "report":
        report()
    elif cmd == "run":
        snapshot()
        report()
    elif cmd == "diff" and len(argv) > 2:
        conn = connect()
        try:
            row = conn.execute("SELECT * FROM versions WHERE id = ?", (int(argv[2]),)).fetchone()
            since = None
            if row and "--from" in argv[3:-1]:
                since = conn.execute("SELECT * FROM versions WHERE id = ? AND file = ?", (int(argv[argv.index("--from") + 1]), row["file"])).fetchone()
                if since is None:
                    print(f"change #{argv[argv.index('--from') + 1]} is not an earlier version of the same file")
                    return 2
            print(diff_text(conn, row, since=since) if row else f"no change #{argv[2]}")
        finally:
            conn.close()
    elif cmd == "revert" and len(argv) > 2:
        discard = int(argv[argv.index("--discard-newer") + 1]) if "--discard-newer" in argv[3:-1] else 0
        expected = argv[argv.index("--expected-sha") + 1] if "--expected-sha" in argv else None
        print(revert(int(argv[2]), discard, expected))
        report()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
