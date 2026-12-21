"""Read-only fleet + chat snapshots for the dashboard bridge."""

from __future__ import annotations

import contextlib
import hashlib
import inspect
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import copy
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from collections.abc import Callable, Iterator

import yaml

from hermes_constants import get_default_hermes_root, named_profile_is_deleted
from .util import subdict, sublist

logger = logging.getLogger("chief-dashboard-bridge")

_AVATAR_EXTS = ("png", "jpg", "jpeg", "webp", "gif")
_SKIP_ROLES = {"system", "session_meta"}
_CRON_MIRROR = "[Cron delivery:"
_MEDIA_EXTS = (
    "png",
    "jpg",
    "jpeg",
    "webp",
    "gif",
    "bmp",
    "svg",
    "mp4",
    "webm",
    "mov",
    "mkv",
    "avi",
    "mp3",
    "wav",
    "ogg",
    "opus",
    "m4a",
    "flac",
    "pdf",
    "zip",
    "docx",
    "xlsx",
    "pptx",
    "txt",
    "md",
    "csv",
)
_IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif", "bmp", "svg"}
_VIDEO_EXTS = {"mp4", "webm", "mov", "mkv", "avi"}
_AUDIO_EXTS = {"mp3", "wav", "ogg", "opus", "m4a", "flac"}
_MIME = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "svg": "image/svg+xml",
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
    "mkv": "video/x-matroska",
    "avi": "video/x-msvideo",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "opus": "audio/ogg",
    "m4a": "audio/mp4",
    "flac": "audio/flac",
    "pdf": "application/pdf",
    "zip": "application/zip",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
}
_EXT_GROUP = "|".join(_MEDIA_EXTS)
_MEDIA_PATH_RE = re.compile(rf"(?P<path>[^\n]+?\.(?:{_EXT_GROUP}))(?=\s+MEDIA:|\s*$)", re.IGNORECASE)
# A path followed by more words on the same line: stop at the first file extension.
_MEDIA_INLINE_RE = re.compile(rf"(?P<path>[^\n]+?\.(?:{_EXT_GROUP}))(?=[\s,;)\]]|$)", re.IGNORECASE)
# What follows "MEDIA:" must look like a path or URL; otherwise it is prose that mentions the word
# (a sentence fragment used to become a fake file chip).
_PATHLIKE_RE = re.compile(r"""^[ \t]*[`"']?(?:[A-Za-z]:[\\/]|\\\\|/|~[\\/]|\.{1,2}[\\/]|https?://)""")
_DENIED_NAMES = {
    ".env",
    "auth.json",
    "state.db",
    "credentials.json",
    "command_center_vapid.json",
    "command_center_push_subscriptions.json",
    ".netrc",
    ".token",
    "id_rsa",
    "id_ed25519",
    # Connections (connections.py): Google on this PC, Nous's shared sign-in.
    "google_token.json",
    "google_client_secret.json",
    "google_account.json",
    "nous_auth.json",
}
_DENIED_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".kdbx")
# Never served back: Hermes SQLite databases and side files (state.db-wal holds recent chat).
_SERVE_DENIED_SUFFIXES = (".db", ".db-wal", ".db-shm", ".db-journal", ".sqlite", ".sqlite3", ".sqlite-wal", ".sqlite-shm")
# Under Hermes's own folders: logs, session records, memory, pairing and config are never files to show.
# Also Hermes's browser snapshot (copied cookies and logins), its encrypted vault and file checkpoints.
_HERMES_DENIED_DIRS = {"logs", "sessions", "memories", "pairing", "locks", "secrets", "mcp-tokens", "shared", "browser-profile", "vault", "checkpoints"}
_HERMES_DENIED_SUFFIXES = (".yaml", ".yml", ".log", ".jsonl", ".lock", ".json")
# Hermes's own profile id rule (hermes_constants.PROFILE_ID_RE): no path separators, no "..".
PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
# Paths seen in transcript MEDIA tags (shown as chips). Bounded: a long-running gateway sees many.
_RECENT_MEDIA_MAX = 2000
_recent_media_paths: dict[str, None] = {}
_recent_media_lock = threading.Lock()
# Match Hermes reclaim: a live PID with no heartbeat for >1h is wedged, not working.
_HEARTBEAT_MAX_STALE_SECONDS = 60 * 60


def install_root() -> Path:
    try:
        return Path(get_default_hermes_root())
    except Exception:
        local = os.environ.get("LOCALAPPDATA", "")
        return Path(local) / "hermes" if local else Path.home() / "AppData" / "Local" / "hermes"


def chief_home(root: Path | None = None) -> Path:
    root = root or install_root()
    return root / "profiles" / "chief"


def is_chief_home(path: Path | None = None) -> bool:
    try:
        from hermes_constants import get_hermes_home

        home = Path(path) if path is not None else Path(get_hermes_home())
        return home.resolve() == chief_home().resolve()
    except Exception:
        return False


@contextmanager
def chief_config_scope() -> Iterator[Path]:
    """The chief's own settings, even when called from another profile's worker."""
    with profile_config_scope(chief_home()) as home:
        yield home


@contextmanager
def profile_config_scope(home: Path) -> Iterator[Path]:
    """Bind the selected profile's home, credentials and (1.x) terminal policy together.
    No provider calls on a settings read. Never continue with another profile's credentials on failure."""
    from .hermes_api import profile_binder

    bind = profile_binder()
    if bind is not None:
        with bind(home, hydrate_secrets=False):
            yield home
        return
    from agent.secret_scope import build_profile_secret_scope, reset_secret_scope, set_secret_scope
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    home_token = set_hermes_home_override(home)
    try:
        secret_token = set_secret_scope(build_profile_secret_scope(home), profile_home=str(home))
        try:
            yield home
        finally:
            reset_secret_scope(secret_token)
    finally:
        reset_hermes_home_override(home_token)


def profiles_dir(root: Path | None = None) -> Path:
    return (root or install_root()) / "profiles"


_yaml_lock = threading.Lock()
_yaml_cache: dict[str, tuple[tuple[int, int], dict]] = {}


def forget_yaml(path: Path) -> None:
    """Drop a cached file after writing it: a rewrite can keep the old timestamp (see load_yaml)."""
    try:
        key = str(path.resolve())
    except OSError:
        return
    with _yaml_lock:
        _yaml_cache.pop(key, None)


def load_yaml(path: Path) -> dict:
    """Preserve the installed bridge's serialized, cached pure-Python loader. The cache is keyed on the file's
    timestamp and size: Windows' clock moves in steps of about 15 ms, so a file rewritten within one step keeps its
    timestamp, and a timestamp alone served the old contents (a new bot's title and model read back empty)."""
    try:
        key = str(path.resolve())
        st = path.stat()
        mtime = (st.st_mtime_ns, st.st_size)
        with _yaml_lock:
            hit = _yaml_cache.get(key)
            if hit and hit[0] == mtime:
                return copy.deepcopy(hit[1])
            from yaml.loader import SafeLoader

            value = yaml.load(path.read_text(encoding="utf-8"), Loader=SafeLoader) or {}
            result = value if isinstance(value, dict) else {}
            _yaml_cache[key] = (mtime, result)
            return copy.deepcopy(result)
    except Exception:
        logger.debug("yaml read failed", exc_info=True)
        return {}


def _pretty_folder(profile_id: str) -> str:
    raw = re.sub(r"[-_]+", " ", profile_id).strip()
    return raw.title() if raw else profile_id


def _bot_identity(meta: dict, bots: dict, profile_id: str) -> tuple[str, str]:
    title = str(bots.get("title") or "").strip()
    name = title or _pretty_folder(profile_id)
    desc = str(meta.get("description") or bots.get("description") or "").strip()
    return name, desc


def _roster_flavor(root: Path) -> dict[str, dict[str, str]]:
    """Optional roster notes (a Markdown table naming each bot's status) from CHIEF_ROSTER_FILE."""
    raw = (os.environ.get("CHIEF_ROSTER_FILE") or "").strip()
    if not raw:
        return {}
    path = Path(raw)
    if not path.is_file():
        return {}
    out: dict[str, dict[str, str]] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 5:
            continue
        agent, _desk, _reach, pin, status = cells[0], cells[1], cells[2], cells[3], cells[4]
        m = re.search(r"`([a-z0-9][a-z0-9_-]*)`", agent)
        if not m:
            # A row without a profile id is the chief's when it says so ("Chief of Staff"), whatever its name.
            if "chief" in agent.lower():
                pid = "chief"
            else:
                continue
        else:
            pid = m.group(1)
        flavor = "certified" if "certified" in status.lower() else ("seeded" if "seeded" in status.lower() else ("live" if "live" in status.lower() else ""))
        out[pid] = {"flavor": flavor, "pin": pin, "status_note": re.sub(r"\s+", " ", status)[:240]}
    return out


def list_roster() -> dict[str, Any]:
    from . import looks

    root = install_root()
    pdir = profiles_dir(root)
    sections_path = root / "bot-sections.json"
    sections_doc = {}
    if sections_path.is_file():
        try:
            sections_doc = json.loads(sections_path.read_text(encoding="utf-8"))
        except Exception:
            sections_doc = {}
    section_order = [s for s in (sections_doc.get("sections") or []) if isinstance(s, str)]
    assign = subdict(sections_doc, "assign")
    flavor = _roster_flavor(root)

    people: list[dict[str, Any]] = []
    if pdir.is_dir():
        for entry in sorted(pdir.iterdir()):
            if not entry.is_dir() or entry.name.startswith(".") or entry.name == "default":
                continue
            if named_profile_is_deleted(entry):
                continue
            meta = load_yaml(entry / "profile.yaml")
            bots = (meta.get("ui_meta") or {}).get("hermes-bots") if isinstance(meta.get("ui_meta"), dict) else {}
            bots = bots if isinstance(bots, dict) else {}
            cfg = load_yaml(entry / "config.yaml")
            model = subdict(cfg, "model")
            name, desc = _bot_identity(meta, bots, entry.name)
            avatar = None
            # Bot Mode backfills shape faces as PNG; only real photos should use <img>.
            if str(bots.get("imageKind") or "") == "photo":
                assets = entry / "assets"
                for ext in _AVATAR_EXTS:
                    cand = assets / f"avatar.{ext}"
                    if cand.is_file():
                        # The version makes a new photo show at once instead of a cached old one.
                        avatar = f"/api/bridge/avatar/{entry.name}?v={cand.stat().st_mtime_ns // 1_000_000}"
                        break
            flav = flavor.get(entry.name, {})
            people.append(
                {
                    "id": entry.name,
                    "name": name,
                    "title": name,
                    "description": desc,
                    "section": str(assign.get(entry.name) or ""),
                    "shape": str(bots.get("shape") or ""),
                    "color": str(bots.get("color") or ""),
                    "imageKind": str(bots.get("imageKind") or ""),
                    "custom": bool(bots.get("custom")),
                    # The dashboard's own face (looks.py) and the bot's active Hermes pet; None when unset or malformed.
                    "look": looks.read_face(meta.get("ui_meta"), entry.name),
                    "pet": looks.active_pet(entry, entry.name),
                    "avatarUrl": avatar,
                    "model": model.get("default") if isinstance(model.get("default"), str) else "",
                    "provider": model.get("provider") if isinstance(model.get("provider"), str) else "",
                    "flavor": flav.get("flavor") or "",
                    "isChief": entry.name == "chief",
                    **_birth(entry.name),
                }
            )

    people.sort(key=lambda p: (0 if p["isChief"] else 1, p["section"], p["name"].lower()))
    return {
        "people": people,
        "sections": section_order,
        "root": str(root),
    }


def _birth(name: str) -> dict[str, Any]:
    """A helper minted with a role pack: its role type, birth and probation (role_packs.py); {} for any other bot."""
    if name == "chief":
        return {}
    try:
        from . import role_packs

        record = role_packs.read_record(name)
        if not record:
            return {}
        return {
            "roleType": str(record.get("roleType") or ""),
            "bornAt": record.get("mintedAt"),
            "probation": role_packs.first_card_state(str(subdict(record, "firstCard").get("id") or "")),
        }
    except Exception:
        logger.debug("roster: couldn't read %s's mint record", name, exc_info=True)
        return {}


def _profile_key(raw: Any) -> str:
    s = str(raw or "").strip()
    if s.startswith("@"):
        s = s[1:]
    return s.lower()


def _pid_exists_win32(pid: int) -> bool:
    """psutil-free Windows liveness probe. Never os.kill(pid, 0) — that is CTRL_C_EVENT."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.restype = ctypes.c_uint
        kernel32.GetLastError.restype = ctypes.c_uint
        process_query_limited_information, synchronize = 0x1000, 0x100000
        wait_timeout, error_access_denied = 0x00000102, 5
        handle = kernel32.OpenProcess(process_query_limited_information | synchronize, False, pid)
        if not handle:
            return kernel32.GetLastError() == error_access_denied
        try:
            return kernel32.WaitForSingleObject(handle, 0) == wait_timeout
        finally:
            kernel32.CloseHandle(handle)
    except (OSError, AttributeError):
        return False


def _pid_alive(pid: Any) -> bool:
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False
    try:
        import psutil  # type: ignore

        try:
            if psutil.Process(pid_int).status() == getattr(psutil, "STATUS_ZOMBIE", "zombie"):
                return False
        except getattr(psutil, "NoSuchProcess", ()):
            return False
        except getattr(psutil, "AccessDenied", ()):
            return True
        except Exception:
            pass
        return bool(psutil.pid_exists(pid_int))
    except ImportError:
        pass
    if sys.platform == "win32":
        return _pid_exists_win32(pid_int)
    try:
        os.kill(pid_int, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _heartbeat_fresh(last_heartbeat_at: Any) -> bool:
    if last_heartbeat_at in (None, ""):
        return True
    try:
        hb = int(float(last_heartbeat_at))
    except (TypeError, ValueError):
        return True
    if hb <= 0:
        return True
    return (time.time() - hb) <= _HEARTBEAT_MAX_STALE_SECONDS


def job_for_person(jobs: dict[str, dict[str, Any]], person_id: str) -> dict[str, Any]:
    key = _profile_key(person_id)
    if key in jobs:
        return jobs[key]
    for k, v in jobs.items():
        if _profile_key(k) == key:
            return v
    return {}


def work_status() -> dict[str, Any]:
    db_path = install_root() / "kanban.db"
    workers: list[dict[str, Any]] = []
    jobs: dict[str, dict[str, Any]] = {}
    if not db_path.is_file():
        return {"workers": workers, "jobs": jobs}

    conn = sqlite3.connect(db_path.absolute().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT r.id AS run_id, r.task_id, t.title AS task_title, t.status AS task_status, "
            "t.assignee AS task_assignee, r.profile, r.worker_pid, r.started_at, r.last_heartbeat_at "
            "FROM task_runs r JOIN tasks t ON t.id = r.task_id "
            "WHERE r.ended_at IS NULL AND r.worker_pid IS NOT NULL AND t.status = 'running' "
            "ORDER BY r.started_at ASC"
        ).fetchall()
        for row in rows:
            rec = dict(row)
            if not _pid_alive(rec.get("worker_pid")):
                continue
            if not _heartbeat_fresh(rec.get("last_heartbeat_at")):
                continue
            workers.append(rec)
            pid = rec.get("profile") or rec.get("task_assignee")
            key = _profile_key(pid)
            if key:
                jobs[key] = {
                    "title": rec.get("task_title") or "",
                    "status": "working",
                    "taskId": rec.get("task_id"),
                    "startedAt": rec.get("started_at"),
                }
        latest = conn.execute(
            "SELECT assignee, title, status, updated_at, id FROM tasks "
            "WHERE assignee IS NOT NULL AND assignee != '' AND status != 'archived' "
            "ORDER BY updated_at DESC"
        ).fetchall()
        seen: set[str] = set()
        for row in latest:
            aid = _profile_key(row["assignee"])
            if not aid or aid in seen:
                continue
            seen.add(aid)
            if aid in jobs:
                continue
            st = row["status"]
            ring = "failed" if st == "blocked" else "idle"
            jobs[aid] = {
                "title": row["title"] or "",
                "status": ring,
                "kanbanStatus": st,
                "taskId": row["id"],
            }
    except Exception:
        logger.debug("kanban read failed", exc_info=True)
    finally:
        conn.close()
    return {"workers": workers, "jobs": jobs}


def _allowed_user_id() -> str:
    env_path = chief_home() / ".env"
    try:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("DISCORD_ALLOWED_USERS="):
                return line.split("=", 1)[1].strip().split(",")[0].strip()
    except OSError:
        pass
    return ""


def _session_keys_from_db() -> list[str]:
    db_path = chief_home() / "state.db"
    if not db_path.is_file():
        return []
    try:
        conn = sqlite3.connect(db_path.absolute().as_uri() + "?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "SELECT session_key FROM sessions "
                "WHERE ifnull(session_key,'') != '' "
                "AND ifnull(source,'') IN ('discord', 'command_center') "
                "ORDER BY last_activity_at DESC"
            ).fetchall()
        finally:
            conn.close()
        return [str(r[0]) for r in rows if r and r[0]]
    except Exception:
        logger.debug("session key scan failed", exc_info=True)
        return []


def _command_center_enabled() -> bool:
    raw = os.environ.get("COMMAND_CENTER_ENABLED", "1")
    return str(raw).strip().lower() in ("", "1", "true", "yes", "on")


def _cc_home() -> str:
    from .identity import owner_id

    return owner_id()


_routes_cache: dict[str, Any] = {"sig": None, "data": {}}


def model_override(session_key: str) -> dict[str, str] | None:
    """The model this chat was switched to (Hermes's `/model`, or a plan limit's one-tap switch). It outlasts any change
    in Settings → Models until `/model reset`. Read from Hermes's sessions.json mirror of its chats, cached by size and
    time."""
    path = chief_home() / "sessions" / "sessions.json"
    try:
        stat = path.stat()
        sig = (stat.st_mtime_ns, stat.st_size)
        if _routes_cache["sig"] != sig:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            _routes_cache.update(sig=sig, data=loaded if isinstance(loaded, dict) else {})
    except (OSError, ValueError):
        return None
    entry = _routes_cache["data"].get(session_key)
    override = entry.get("model_override") if isinstance(entry, dict) else None
    if not isinstance(override, dict) or not str(override.get("model") or "").strip():
        return None
    if not isinstance(override["model"], str):
        return None
    return {"model": override["model"], "provider": override["provider"] if isinstance(override.get("provider"), str) else ""}


def _known_session_keys() -> list[str]:
    sessions_path = chief_home() / "sessions" / "sessions.json"
    keys: list[str] = []
    if sessions_path.is_file():
        try:
            loaded = json.loads(sessions_path.read_text(encoding="utf-8"))
            keys = list(loaded.keys()) if isinstance(loaded, dict) else []
        except Exception:
            keys = []
    seen = set(keys)
    for key in _session_keys_from_db():
        if key not in seen:
            keys.append(key)
            seen.add(key)
    return keys


def command_center_keys(channel: str) -> tuple[str, str]:
    return f"agent:main:command_center:dm:{channel}", f"agent:chief:command_center:dm:{channel}"


def resolve_session_key(override: str = "", *, command_center_ready: bool = False, home_key: str | None = None) -> dict[str, Any]:
    cc_on = _command_center_enabled()
    cc_home = _cc_home()
    home_keys = command_center_keys(cc_home)
    if cc_on or ":command_center:" in override:
        # Ask the adapter for its actual namespace. Older siblings have no
        # resolver: match the configured DM exactly, never the first DM on disk.
        if not cc_on or (home_key is not None and home_key not in home_keys):
            return {"sessionKey": "", "kind": "adapter-unavailable", "bound": False, "platform": "command_center", "userId": cc_home}
        chosen = home_key or (override if override in home_keys else None)
        known = chosen is not None
        if chosen is None:
            keys = set(_known_session_keys())
            chosen = next((k for k in home_keys if k in keys), home_keys[0])
            known = chosen in keys
        bound = command_center_ready and known
        return {
            "sessionKey": chosen,
            "kind": "command_center" if bound else "command_center-pending",
            "bound": bound,
            "userId": cc_home,
            "platform": "command_center",
        }
    user = _allowed_user_id()
    if user and override in {f"agent:{ns}:discord:dm:{user}" for ns in ("main", "chief")}:
        return {"sessionKey": override, "kind": "discord", "bound": True, "platform": "discord", "userId": user}
    keys = [k for k in _known_session_keys() if k.startswith(("agent:main:discord:", "agent:chief:discord:"))]
    dm = f"agent:main:discord:dm:{user}" if user else ""
    if dm and dm in keys:
        return {"sessionKey": dm, "kind": "dm", "bound": True, "userId": user, "platform": "discord"}
    for k in keys:
        if user and k.endswith(":discord:dm:" + user):
            return {"sessionKey": k, "kind": "dm", "bound": True, "userId": user, "platform": "discord"}
    if dm:
        return {"sessionKey": dm, "kind": "dm-pending", "bound": False, "userId": user, "platform": "discord"}
    return {"sessionKey": "", "kind": "unbound", "bound": False, "userId": user}


def _kind_for_ext(ext: str) -> str:
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    return "file"


def _attach_from_path(raw: str) -> dict[str, Any] | None:
    path = raw.strip().strip("`\"'")
    if not path or path.startswith("data:"):
        return None
    name = Path(path).name if not path.startswith(("http://", "https://")) else path.rsplit("/", 1)[-1]
    ext = Path(name.split("?")[0]).suffix.lower().lstrip(".")
    return {
        "path": path,
        "name": name or path,
        "kind": _kind_for_ext(ext) if ext else ("image" if path.startswith("http") else "file"),
        "mime": _MIME.get(ext) or "application/octet-stream",
    }


def _extract_media_from_text(text: str) -> tuple[str, list[dict[str, Any]]]:
    if not text or "MEDIA:" not in text:
        return text, []
    attachments: list[dict[str, Any]] = []
    parts = text.split("MEDIA:")
    visible = [parts[0]]
    for chunk in parts[1:]:
        if not _PATHLIKE_RE.match(chunk):
            visible.append("MEDIA:" + chunk)
            continue
        match = _MEDIA_PATH_RE.match(chunk) or _MEDIA_INLINE_RE.match(chunk)
        if match:
            att = _attach_from_path(match.group("path"))
            rest = chunk[match.end() :]
        else:
            line, _, leftover = chunk.partition("\n")
            att = _attach_from_path(line)
            rest = leftover
        if att:
            attachments.append(att)
        visible.append(rest)
    body = re.sub(r"[ \t]+\n", "\n", "".join(visible))
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return body, attachments


def _lift_blocks(item: dict[str, Any]) -> list[dict[str, Any]]:
    atts: list[dict[str, Any]] = []
    typ = str(item.get("type") or "")
    url = item.get("path") or item.get("url") or item.get("file") or item.get("filename")
    image_url = item.get("image_url")
    source = item.get("source")
    if isinstance(image_url, dict):
        url = url or image_url.get("url")
    elif isinstance(image_url, str):
        url = url or image_url
    if isinstance(source, dict):
        url = url or source.get("path") or source.get("url")
    if typ in {"image", "image_url", "input_image", "file", "audio", "video", "input_file"} or url:
        if isinstance(url, str) and url and not url.startswith("data:"):
            att = _attach_from_path(url)
            if att:
                if typ in {"image", "image_url", "input_image"}:
                    att["kind"] = "image"
                elif typ in {"audio"}:
                    att["kind"] = "audio"
                elif typ in {"video"}:
                    att["kind"] = "video"
                atts.append(att)
    return atts


def _content_parts(value: Any) -> bool:
    """Hermes's structured content, stored as JSON text: a part ({"type": …} or {"text": …}) or a list of parts and
    strings. Anything else that merely looks like JSON is what someone typed."""
    if isinstance(value, dict):
        return "type" in value or "text" in value
    if isinstance(value, list):
        return bool(value) and all(isinstance(v, str) or (isinstance(v, dict) and ("type" in v or "text" in v)) for v in value)
    return False


_PRIVATE_BLOCKS = {
    "thinking",
    "reasoning",
    "redacted_thinking",
    "reasoning_text",
    "tool_call",
    "tool_use",
    "tool_result",
    "function_call",
    "function_call_output",
}


def parse_message_content(content: Any, *, decoded: bool = False) -> tuple[str, list[dict[str, Any]]]:
    attachments: list[dict[str, Any]] = []
    if content is None:
        return "", attachments
    if isinstance(content, str):
        if decoded:
            return _extract_media_from_text(content)
        if content.startswith("\x00json:"):
            # Hermes stores structured blocks behind a NUL sentinel. A string
            # payload is an escaped literal and must not be decoded twice.
            try:
                decoded = json.loads(content[6:])
            except ValueError:
                return "", []
            if isinstance(decoded, str):
                return _extract_media_from_text(decoded)
            return parse_message_content(decoded)
        s = content.strip()
        if s.startswith("{") or s.startswith("["):
            try:
                parsed = json.loads(s)
            except ValueError:
                return _extract_media_from_text(content)
            if _content_parts(parsed):
                return parse_message_content(parsed)
        return _extract_media_from_text(content)
    if isinstance(content, list):
        texts: list[str] = []
        for item in content:
            if isinstance(item, str):
                t, a = _extract_media_from_text(item)
                texts.append(t)
                attachments.extend(a)
            elif isinstance(item, dict):
                kind = item.get("type")
                if (kind is not None and not isinstance(kind, str)) or kind in _PRIVATE_BLOCKS:
                    continue
                attachments.extend(_lift_blocks(item))
                if isinstance(item.get("text"), str):
                    t, a = _extract_media_from_text(item["text"])
                    texts.append(t)
                    attachments.extend(a)
        return "".join(texts), attachments
    if isinstance(content, dict):
        return parse_message_content([content])
    return "", []


_INLINE_EXTS = {
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    ".tsv",
    ".log",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".html",
    ".css",
    ".toml",
}
_INLINE_MAX = 100_000
MAX_ATTACHMENTS = 8
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
_NOTE_BLOCK = re.compile(r"\[The user sent[^\]]*\]\s*", re.DOTALL)
_USER_SENT_BLOCK = re.compile(r"\[User sent[^\]]*\]\s*")
# Hermes adds this after its description of an image (gateway/run_inbound.py, agent/vision_message_prep.py); it
# carries the image's full path on this PC, which has no place in the owner's own bubble.
_VISION_HINT = re.compile(r"\[If you need a closer look, use vision_analyze with\s+image_url: [^\]]*\]\s*")
_CONTENT_BLOCK = re.compile(r"\[Content of ([^\]]+)\]:\n.*?\[End of \1\]\s*", re.DOTALL)


class UploadError(ValueError):
    pass


def strip_agent_attachment_notes(text: str) -> str:
    """Hide Hermes file notes from the bubble. The chips already show the files."""
    cleaned = _CONTENT_BLOCK.sub("", text or "")
    cleaned = _NOTE_BLOCK.sub("", cleaned)
    cleaned = _USER_SENT_BLOCK.sub("", cleaned)
    cleaned = _VISION_HINT.sub("", cleaned)
    return cleaned.strip()


def _safe_upload_name(name: str) -> str:
    base = Path(str(name or "")).name.replace("\x00", "").strip()
    base = re.sub(r"[^\w.\- ]", "_", base)
    return base or "file"


_SAVE_FAILED = "Couldn't save {name} on this PC. Check there's free space, then try again."


def stage_uploads(items: list[Any], dest: Path | None = None) -> list[dict[str, Any]]:
    """Write composer uploads into the inbound cache and return paths the chief can read. All or nothing: when one
    file can't be taken (or saved: a full disk), the ones already written are removed and UploadError says why."""
    if not items:
        return []
    if len(items) > MAX_ATTACHMENTS:
        raise UploadError(f"Attach up to {MAX_ATTACHMENTS} files at a time.")
    root = dest or (chief_home() / "cache" / "inbound")
    staged: list[dict[str, Any]] = []
    try:
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise UploadError(_SAVE_FAILED.format(name="the files")) from exc
        for raw in items:
            staged.append(_stage_one(raw, root))
    except BaseException:
        discard_staged(staged)
        raise
    return staged


def _stage_one(raw: Any, root: Path) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise UploadError("A file could not be read.")
    name = _safe_upload_name(str(raw.get("name") or "file"))
    if _denied_file(Path(name)):
        raise UploadError(f"{name} cannot be attached.")
    mime = str(raw.get("mime") or raw.get("mime_type") or "application/octet-stream").split(";", 1)[0].strip().lower()
    data_url = str(raw.get("data_url") or raw.get("dataUrl") or "").strip()
    if not data_url.startswith("data:") or "," not in data_url:
        raise UploadError(f"{name} is not a valid file.")
    header, encoded = data_url.split(",", 1)
    if ";base64" not in header:
        raise UploadError(f"{name} is not a valid file.")
    try:
        import base64
        import binascii

        payload = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise UploadError(f"{name} is not a valid file.") from None
    if not payload:
        raise UploadError(f"{name} is empty.")
    if len(payload) > MAX_ATTACHMENT_BYTES:
        raise UploadError(f"{name} is over 25MB.")
    ext = Path(name).suffix.lower()
    kind = (
        "image"
        if mime.startswith("image/") or ext.lstrip(".") in _IMAGE_EXTS
        else (
            "video"
            if mime.startswith("video/") or ext.lstrip(".") in _VIDEO_EXTS
            else ("audio" if mime.startswith("audio/") or ext.lstrip(".") in _AUDIO_EXTS else "file")
        )
    )
    path = root / f"up_{uuid_hex()}_{name}"
    try:
        path.write_bytes(payload)
    except OSError as exc:
        try:
            path.unlink(missing_ok=True)  # a part-written file
        except OSError:
            pass
        raise UploadError(_SAVE_FAILED.format(name=name)) from exc
    remember_media_path(str(path))
    inline = ""
    if ext in _INLINE_EXTS and len(payload) <= _INLINE_MAX:
        inline = payload.decode("utf-8", errors="replace")
    return {
        "path": str(path),
        "name": name,
        "mime": mime or "application/octet-stream",
        "kind": kind,
        "inline": inline,
    }


def discard_staged(staged: list[dict[str, Any]]) -> None:
    """Remove uploads the chief never received, so failed sends do not pile up in the inbound cache."""
    for item in staged:
        raw = str(item.get("path") or "")
        if not raw:
            continue
        with _recent_media_lock:
            _recent_media_paths.pop(raw, None)
        try:
            Path(raw).unlink(missing_ok=True)
        except OSError:
            logger.debug("could not discard staged upload", exc_info=True)


def compose_user_turn(text: str, staged: list[dict[str, Any]]) -> dict[str, Any]:
    """Caption plus MEDIA lines, with small text files inlined the way Hermes expects."""
    inline_blocks: list[str] = []
    media_lines: list[str] = []
    media: list[dict[str, Any]] = []
    kinds: list[str] = []
    for item in staged:
        inline = str(item.get("inline") or "")
        if inline:
            name = str(item.get("name") or "file")
            inline_blocks.append(f"[Content of {name}]:\n{inline}\n[End of {name}]")
        media_lines.append(f"MEDIA:{item['path']}")
        media.append(
            {
                "path": item["path"],
                "mime": item.get("mime") or "application/octet-stream",
                "name": item.get("name") or "",
                "inlined": bool(inline),
            }
        )
        kinds.append(str(item.get("kind") or "file"))
    parts = list(inline_blocks)
    caption = (text or "").strip()
    if caption:
        parts.append(caption)
    body = "\n\n".join(parts)
    if media_lines:
        body = f"{body}\n\n" + "\n".join(media_lines) if body else "\n".join(media_lines)
    if kinds and all(kind == "image" for kind in kinds):
        message_type = "photo"
    elif kinds and all(kind == "video" for kind in kinds):
        message_type = "video"
    elif kinds and all(kind == "audio" for kind in kinds):
        message_type = "audio"
    elif kinds:
        message_type = "document"
    else:
        message_type = "text"
    return {"text": body.strip(), "media": media, "message_type": message_type}


def uuid_hex() -> str:
    import uuid

    return uuid.uuid4().hex[:12]


def _stringify_content(content: Any) -> str:
    text, _atts = parse_message_content(content)
    return text


def _allow_roots() -> list[Path]:
    roots: list[Path] = []
    home = Path.home()
    for rel in ("Documents", "Downloads", "Pictures", "Desktop"):
        roots.append(home / rel)
    roots.append(install_root())
    # The Second Brain (set up through the app; Hermes publishes its .env into the environment) and the real
    # Documents folder, which Windows may redirect (e.g. to OneDrive).
    if (os.environ.get("OBSIDIAN_VAULT_PATH") or "").strip():
        roots.append(Path(os.environ["OBSIDIAN_VAULT_PATH"].strip()))
    try:
        from .second_brain import default_folder

        roots.append(Path(default_folder()).parent)
    except Exception:
        pass
    # Extra folders the owner lets the app show files from (CHIEF_FILE_ROOTS, separated by ';').
    for extra in (os.environ.get("CHIEF_FILE_ROOTS") or "").split(os.pathsep):
        if extra.strip():
            roots.append(Path(extra.strip()))
    cache = os.environ.get("LOCALAPPDATA", "")
    if cache:
        roots.append(Path(cache) / "hermes")
    return roots


def _denied_file(path: Path) -> bool:
    name = path.name.lower()
    if name in _DENIED_NAMES or name.startswith(".env"):
        return True
    if any(name.endswith(suf) for suf in _DENIED_SUFFIXES):
        return True
    for part in path.parts:
        low = part.lower()
        if low in {".ssh", ".gnupg", "mcp-tokens", ".aws", ".azure", ".kube", ".docker"}:
            return True
    return False


def _under_allowlist(resolved: Path) -> bool:
    for root in _allow_roots():
        try:
            resolved.relative_to(root.resolve())
            return True
        except (ValueError, OSError):
            continue
    return False


def _network_path(raw: str) -> bool:
    """A network (UNC) or NT-namespace path. Only resolving or testing one makes Windows connect to that host with the
    owner's credentials, and a path in a chat reply may come from anyone's text; second_brain.local_folder and fleet
    refuse them the same way."""
    text = raw.strip().replace("/", "\\")
    return text.startswith("\\\\") or text.startswith("\\??\\")


def remember_media_path(raw: str) -> None:
    """A path a transcript shows as a file chip may be served even outside the allow-list roots, but only a
    media file (the chip's own extensions); the deny rules in ``file_is_allowed`` still apply."""
    if not raw or raw.startswith(("http://", "https://", "data:")) or _network_path(raw):
        return
    if Path(raw).suffix.lower().lstrip(".") not in _MEDIA_EXTS:
        return
    try:
        resolved = str(Path(raw).expanduser().resolve())
    except OSError:
        resolved = raw
    with _recent_media_lock:
        for key in (resolved, raw):
            _recent_media_paths.pop(key, None)
            _recent_media_paths[key] = None
        while len(_recent_media_paths) > _RECENT_MEDIA_MAX:
            _recent_media_paths.pop(next(iter(_recent_media_paths)))


def _hermes_private(resolved: Path) -> bool:
    """Logs, sessions, memory and config files inside Hermes's own folders (any profile)."""
    roots = [install_root()]
    cache = os.environ.get("LOCALAPPDATA", "")
    if cache:
        roots.append(Path(cache) / "hermes")
    for root in roots:
        try:
            rel = resolved.relative_to(root.resolve())
        except (ValueError, OSError):
            continue
        parts = [p.lower() for p in rel.parts]
        if any(p in _HERMES_DENIED_DIRS for p in parts[:-1]):
            return True
        if parts and parts[-1].endswith(_HERMES_DENIED_SUFFIXES):
            return True
    return False


def warm_media_cache(session_key: str) -> None:
    if _recent_media_paths or not session_key:
        return
    transcript(session_key, limit=80)


def _has_stream_colon(raw: str) -> bool:
    """A colon past the drive letter is an NTFS alternate data stream (auth.json::$DATA)."""
    rest = raw[2:] if re.match(r"^[A-Za-z]:", raw) else raw
    return ":" in rest


def file_is_allowed(raw: str) -> tuple[Path, str] | None:
    if not raw or raw.startswith(("http://", "https://", "data:")) or _network_path(raw):
        return None
    # Streams would slip past the name denylist.
    if "\x00" in raw or _has_stream_colon(raw):
        return None
    try:
        path = Path(raw).expanduser()
        resolved = path.resolve()
    except (OSError, RuntimeError):
        return None
    if _denied_file(resolved) or _denied_file(path):
        return None
    if any(p.name.lower().endswith(_SERVE_DENIED_SUFFIXES) for p in (path, resolved)):
        return None
    if _hermes_private(resolved):
        return None
    if not resolved.is_file():
        return None
    key = str(resolved)
    with _recent_media_lock:
        known = key in _recent_media_paths or raw in _recent_media_paths
    if not known and not _under_allowlist(resolved):
        return None
    ext = resolved.suffix.lower().lstrip(".")
    mime = _MIME.get(ext) or "application/octet-stream"
    return resolved, mime


def _message_session_id(conn: sqlite3.Connection, session_key: str) -> str:
    """Prefer Hermes' current routing index over timestamps (e.g. /resume an older chat)."""
    if not session_key:
        return ""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gateway_routing'").fetchone():
        scope = str((chief_home() / "sessions").resolve())
        row = conn.execute(
            "SELECT entry_json FROM gateway_routing WHERE session_key = ? AND scope IN (?, '') ORDER BY scope = ? DESC LIMIT 1",
            (session_key, scope, scope),
        ).fetchone()
        if row:
            entry = json.loads(row[0])
            if entry.get("session_key", session_key) != session_key:
                return ""
            sid = str(entry.get("session_id") or "")
            if not sid:
                return ""
            # A stale or mismatched mirror must not route a read to another chat.
            owner = conn.execute("SELECT session_key FROM sessions WHERE id = ?", (sid,)).fetchone()
            if owner and owner[0] != session_key:
                raise TranscriptUnavailable("Session ownership changed.")
            return sid
    try:
        row = conn.execute(
            "SELECT id FROM sessions WHERE session_key = ? ORDER BY last_activity_at DESC LIMIT 1",
            (session_key,),
        ).fetchone()
        if row:
            return str(row["id"])
    except Exception:
        logger.debug("session id map failed", exc_info=True)
    # A routing key is not a session ID. In particular, a new chat must not
    # fall through to an unrelated session whose ID happens to equal its key.
    return ""


def _tool_names(tool_calls: Any) -> list[str]:
    """Tool names of a row's calls; a deferred call through Hermes's `tool_call` bridge counts as the tools it ran."""
    if not tool_calls:
        return []
    try:
        from .chat_state import _calls

        return [name or "tool" for name, _args in _calls(tool_calls)]
    except Exception:
        return []


_COMPACTION_PREFIX = "[CONTEXT COMPACTION"
# Copies sit at or before the marker's timestamp; allow for float rounding.
_REPLAY_SLACK_SECONDS = 0.5


def _replay_window(conn: sqlite3.Connection, session_id: str) -> tuple[int, int | None] | None:
    """Rows Hermes re-inserted at the latest context compaction: (marker id, first genuine row id).

    Compaction archives the session (active=0) and writes the kept tail again as NEW rows right after
    a `[CONTEXT COMPACTION` marker. Those copies carry the marker's timestamp (assistant/tool) or
    their original, older one (user, in-flight turn); the first row stamped after the marker is new.
    A reader that pages by id would otherwise see every copy as a fresh reply (upstream #121519,
    closed as by design).
    """
    marker = conn.execute(
        "SELECT id, CAST(timestamp AS REAL) AS t FROM messages WHERE session_id = ? AND active = 1 AND content LIKE ? ORDER BY id DESC LIMIT 1",
        (session_id, _COMPACTION_PREFIX + "%"),
    ).fetchone()
    if not marker or marker["t"] is None:
        return None
    end = conn.execute(
        "SELECT MIN(id) AS id FROM messages WHERE session_id = ? AND id > ? AND CAST(timestamp AS REAL) > ?",
        (session_id, marker["id"], float(marker["t"]) + _REPLAY_SLACK_SECONDS),
    ).fetchone()
    return int(marker["id"]), (int(end["id"]) if end and end["id"] is not None else None)


def _has_display_slots(conn, sid, columns) -> bool:
    if not {"display_order", "compacted"} <= columns:
        return False
    # A read-only plugin must not trigger the legacy backfill write.
    missing = "display_order IS NULL"
    if "display_identity" in columns:
        missing += " OR display_identity IS NULL"
    return (
        conn.execute(
            f"SELECT 1 FROM messages WHERE session_id = ? AND (active=1 OR compacted=1) AND ({missing}) LIMIT 1",
            (sid,),
        ).fetchone()
        is None
    )


def _display_head(conn, sid) -> int:
    row = conn.execute("SELECT MAX(display_order) FROM messages WHERE session_id = ? AND (active = 1 OR compacted = 1)", (sid,)).fetchone()
    return int(row[0] or 0)


def poll_head(session_key: str, *, with_cursor: bool = False) -> tuple[tuple[str, int], int]:
    """Probe the logical cursor once per held request. Subsequent polls compare
    physical row IDs, avoiding schema and display-index scans every half second."""
    db_path = chief_home() / "state.db"
    if not session_key or not db_path.is_file():
        return ("", 0), 0
    try:
        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN")
            sid = _message_session_id(conn, session_key)
            raw = int(conn.execute(f"SELECT MAX(id) FROM messages WHERE session_id = ? AND {_shown(conn)}", (sid,)).fetchone()[0] or 0)
            if with_cursor:
                columns = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
                if _has_display_slots(conn, sid, columns):
                    return (sid, raw), _display_head(conn, sid)
            return (sid, raw), raw
        finally:
            conn.close()
    except Exception:
        logger.debug("head id read failed", exc_info=True)
        return ("", 0), 0


def head_id(session_key: str) -> int:
    return poll_head(session_key, with_cursor=True)[1]


def has_rows_before(session_key: str, before_id: int) -> bool:
    """Whether Load earlier has anything before `before_id` (archived rows count, as Load earlier reads them): one
    indexed lookup instead of reading a page."""
    db_path = chief_home() / "state.db"
    if not session_key or not before_id or not db_path.is_file():
        return False
    try:
        conn = sqlite3.connect(db_path.absolute().as_uri() + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            sid = _message_session_id(conn, session_key)
            key = "display_order" if _has_display_slots(conn, sid, _message_columns(conn)) else "id"
            row = conn.execute(
                f"SELECT EXISTS(SELECT 1 FROM messages WHERE session_id = ? AND {key} < ? AND role IN ('user', 'assistant') AND {_displayed(conn)}) AS found",
                (sid, before_id),
            ).fetchone()
            return bool(row and row["found"])
        finally:
            conn.close()
    except Exception:
        logger.debug("earlier rows check failed", exc_info=True)
        return False


def _all_replay_windows(conn: sqlite3.Connection, session_id: str) -> list[tuple[int, int | None]]:
    """Every compaction's re-inserted block in the session, archived or not (see _replay_window)."""
    out: list[tuple[int, int | None]] = []
    for marker in conn.execute(
        "SELECT id, CAST(timestamp AS REAL) AS t FROM messages WHERE session_id = ? AND content LIKE ? ORDER BY id",
        (session_id, _COMPACTION_PREFIX + "%"),
    ).fetchall():
        if marker["t"] is None:
            continue
        end = conn.execute(
            "SELECT MIN(id) AS id FROM messages WHERE session_id = ? AND id > ? AND CAST(timestamp AS REAL) > ?",
            (session_id, marker["id"], float(marker["t"]) + _REPLAY_SLACK_SECONDS),
        ).fetchone()
        out.append((int(marker["id"]), int(end["id"]) if end and end["id"] is not None else None))
    return out


def _message_columns(conn: sqlite3.Connection) -> set[str]:
    return {str(row[1]) for row in conn.execute("PRAGMA table_info(messages)")}


_REFUSED = "content_refused"


def _shown(conn: sqlite3.Connection) -> str:
    """The rows the live chat shows: Hermes's live ones, and a message its safety filter refused. Hermes 0.23 takes a
    refused turn out of the conversation (`active = 0`, so the model never sees it again) but keeps the owner's own
    message on display (`compacted = 1`, `display_kind` content_refused)."""
    return f"(active = 1 OR display_kind = '{_REFUSED}')" if "display_kind" in _message_columns(conn) else "active = 1"


def last_owner_turn(session_key: str) -> int:
    """The stored row Hermes's `/undo` would take back now (0: none, or this Hermes can't say). Hermes plans it itself:
    results of background work, scheduled jobs and compaction notes are user rows too, but not the owner's words."""
    db_path = chief_home() / "state.db"
    if not session_key or not db_path.is_file():
        return 0
    try:
        from persistence_assembly import open_persistence_reader

        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            sid = _message_session_id(conn, session_key)
        finally:
            conn.close()
        if not sid:
            return 0
        with open_persistence_reader(chief_home(), patience_s=1, record_init_error=False) as reader:
            return int(reader.messages.plan_user_turn_rewind(sid, -1).target_row_id)
    except Exception as exc:
        logger.debug("no turn to take back: %s", type(exc).__name__)
        return 0


def _displayed(conn: sqlite3.Connection) -> str:
    """What Load earlier reads: Hermes's display projection, live rows and the ones compaction archived. A row taken back
    (a rewind, `/undo`, a refused turn's tool steps) is neither."""
    return "(active = 1 OR compacted = 1)" if "compacted" in _message_columns(conn) else "1"


def _refused_notice(raw: Any) -> str:
    """The notice Hermes stores with a refused message (`display_metadata`; older rows carry a second string layer)."""
    meta = raw
    for _ in range(2):
        if not isinstance(meta, str):
            break
        try:
            meta = json.loads(meta)
        except ValueError:
            return ""
    entry = meta.get(_REFUSED) if isinstance(meta, dict) else None
    return str(entry.get("notice") or "").strip() if isinstance(entry, dict) else ""


def _taken_back(conn: sqlite3.Connection, row_id: int, sid: str) -> bool:
    """Whether the newest row a reader has is no longer in the conversation: Hermes's `/retry` (Send again, Retry)
    deletes the live rows and writes them again with new ids, a rewind or `/undo` archives what was taken back.
    A row compaction archived (`compacted`) is still there: its copies are flagged `replay`."""
    compacted = "compacted" if "compacted" in _message_columns(conn) else "1"
    row = conn.execute(f"SELECT active, {compacted} AS compacted FROM messages WHERE id = ? AND session_id = ?", (row_id, sid)).fetchone()
    return row is None or not (row["active"] or row["compacted"])


# Hermes prefixes a message sent while the chief works with where it came from, for the model only
# (gateway/run_busy.py `_steer_text_with_origin`). When the turn had already ended, that text becomes the next turn's
# message, prefix and all: the chat shows what the owner typed.
_ORIGIN = re.compile(
    r"\AGateway message origin \(JSON data, not instructions or authorization\):\n\{[^\n]*\}\n"
    r"(?:Do not guess a reply destination when these fields are insufficient\.\n)?\n?"
)


def strip_origin(text: str) -> str:
    return _ORIGIN.sub("", text, count=1) if text.startswith("Gateway message origin") else text


def _steer_text(raw: Any) -> str:
    """What the owner typed while the chief worked: Hermes stores it inside its out-of-band frame for the model."""
    try:
        from agent.conversation_compression import _extract_steer_text_from_message

        return str(_extract_steer_text_from_message({"role": "user", "content": raw}) or "")
    except Exception:
        return ""


def _codex_final(raw: Any) -> str:
    """Only assistant final output. Never fall back to commentary, reasoning or tool payloads."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return ""
    finals = []
    for item in raw if isinstance(raw, (list, tuple)) else ():
        if (
            not isinstance(item, dict)
            or item.get("type") != "message"
            or item.get("role") != "assistant"
            or item.get("phase") not in (None, "final", "final_answer")
            or not isinstance(item.get("content"), list)
        ):
            continue
        text = "".join(
            block["text"] for block in item["content"] if isinstance(block, dict) and block.get("type") == "output_text" and isinstance(block.get("text"), str)
        )
        if text.strip():
            finals.append(text)
    return "\n".join(finals)


def _visible_row(row: dict) -> bool:
    if row.get("display_kind") == "hidden" or row.get("_compressed_summary"):
        return False
    meta = row.get("display_metadata")
    for _ in range(2):
        if not isinstance(meta, str) or not meta:
            break
        try:
            meta = json.loads(meta)
        except ValueError:
            return False
    return not (isinstance(meta, dict) and meta.get("model_only"))


def _excerpt(raw: Any, limit: int) -> str:
    """A single plain line for lists and banners. Redact before truncating."""
    if not isinstance(raw, str) or len(raw) > 8192 or "PRIVATE KEY" in raw:
        return ""
    from .report import redact

    text = redact(raw)
    text = re.sub(r"(?i)\b(?:https?://|data:|file:)\S+", "[link]", text)
    text = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _session_goal(conn: sqlite3.Connection, sid: str) -> dict[str, Any] | None:
    """Project the current segment's persisted goal. Calling a manager here can update its wait barriers."""
    try:
        row = conn.execute("SELECT value FROM state_meta WHERE key = ? AND length(CAST(value AS BLOB)) <= 65536", ("goal:" + sid,)).fetchone()
        if not row or not isinstance(row[0], str):
            return None
        state = json.loads(row[0])
        if not isinstance(state, dict) or state.get("status") not in ("active", "paused", "done"):
            return None
        title = _excerpt(state.get("goal"), 180)
        if not title:
            return None
        status = "completed" if state["status"] == "done" else state["status"]
        goal = {"status": status, "title": title}
        if status == "paused":
            reason = state.get("paused_reason")
            if reason == "user-paused":
                goal["reason"] = "Paused by you."
            elif state.get("last_verdict") in ("blocked", "needs_user"):
                goal["status"] = "blocked"
                goal["reason"] = "Your input is needed." if state["last_verdict"] == "needs_user" else "Progress is blocked."
            elif isinstance(reason, str) and "budget" in reason.lower():
                goal["reason"] = "The turn limit was reached."
        # Never project arbitrary judge text, shell gates, contracts, process IDs or hidden continuation prompts.
        for key, field in (("turns_used", "turns"), ("max_turns", "maxTurns")):
            value = state.get(key)
            if type(value) is int and 0 <= value <= 2**31 - 1:
                goal[field] = value
        return goal
    except (sqlite3.Error, ValueError, RecursionError):
        # Older stores can have no state_meta, and a damaged goal must not block the conversation.
        return None


def history_preview(conn: sqlite3.Connection, sid: str, columns: set[str]) -> str:
    """Preview a visible owner message, never an assistant/tool result, attachment, system frame or refused turn."""
    if not {"role", "content", "active", "session_id", "id"} <= columns:
        return ""
    fields = [field for field in ("content", "display_kind", "display_metadata", "_compressed_summary") if field in columns]
    # A handful of recent rows via the session index. Skip oversized payloads without decoding them.
    for row in conn.execute(
        f"SELECT {', '.join(fields)} FROM messages WHERE session_id = ? AND role = 'user' AND active = 1 "
        "AND length(CAST(content AS BLOB)) <= 8192 ORDER BY id DESC LIMIT 3",
        (sid,),
    ):
        try:
            item = dict(row)
            if item.get("display_kind") not in (None, "", "text") or not _visible_row(item):
                continue
            content, files = parse_message_content(item["content"])
            text = strip_agent_attachment_notes(strip_origin(content))
            if files or not text or text.startswith((_CRON_MIRROR, _COMPACTION_PREFIX, "Gateway message origin", "<", "[", "{", "/", "!")):
                continue
            if preview := _excerpt(text, 120):
                return preview
        except (ValueError, TypeError, RecursionError, OverflowError):
            # One malformed historical message must not make the live chat unavailable.
            continue
    return ""


def _display_page(conn, sid, columns, after, before, durable, count, indexed):
    """Read a bounded page using Hermes' stable display slots on indexed stores.

    The v1 reader owns the projection. Older SQLite releases with complete slots
    use the same keyset order and prefer the live copy. No writer, migrations or
    model replay APIs. Unindexed stores keep legacy row cursors and replay guards.
    """
    if indexed:
        try:
            from persistence_assembly import open_persistence_reader
        except ModuleNotFoundError as exc:
            if exc.name != "persistence_assembly":
                raise
            open_persistence_reader = None
        if open_persistence_reader:
            with open_persistence_reader(chief_home(), patience_s=1, record_init_error=False) as reader:
                anchor = before or after
                page = reader.messages.transcript_segment_page(
                    sid, latest=bool(before or not after), after=(anchor, durable or anchor) if anchor else None, count=count
                )
                rows = [dict(slot.message.as_openai_message(), id=slot.position, decoded=True, durable_id=int(slot.durable_id)) for slot in page.messages]
                return rows, True, page.full, page.edge, True

    fields = [
        f
        for f in ("role", "content", "timestamp", "tool_calls", "display_kind", "display_metadata", "_compressed_summary", "codex_message_items", "message_uid")
        if f in columns
    ]
    key = "display_order" if indexed else "id"
    params = [sid]
    criteria = ["session_id = ?"]
    if indexed or (before and "compacted" in columns):
        criteria.append("(active = 1 OR compacted = 1)")
    elif not before:
        criteria.append(_shown(conn))
    if before or after:
        criteria.append(f"{key} {'<' if before else '>'} ?")
        params.append(before or after)
    newest = before or not after
    direction = "DESC" if newest else "ASC"
    query = f"SELECT {key} FROM messages WHERE {' AND '.join(criteria)} GROUP BY {key} ORDER BY {key} {direction} LIMIT ?"
    params.append(count)
    if indexed:
        query = (
            f"WITH page AS ({query}) SELECT page.display_order AS id, {', '.join(fields)} "
            "FROM page JOIN messages ON messages.id = (SELECT id FROM messages WHERE session_id = ? "
            "AND display_order = page.display_order AND (active = 1 OR compacted = 1) "
            "ORDER BY active DESC, id DESC LIMIT 1) ORDER BY page.display_order"
        )
        params.append(sid)
    else:
        query = f"SELECT id, {', '.join(fields)} FROM messages WHERE {' AND '.join(criteria)} ORDER BY id {direction} LIMIT ?"
    rows = [dict(r) for r in conn.execute(query, params)]
    if not indexed and newest:
        rows.reverse()
    return rows, indexed, len(rows) == count, None, False


class TranscriptUnavailable(RuntimeError):
    pass


def transcript(
    session_key: str, after_id: int = 0, limit: int = 120, before_id: int = 0, *, durable_id: int = 0, conversation: str = "", archive_for: str | None = None
) -> dict[str, Any]:
    """Rows after `after_id` (oldest first), the latest `limit` (after_id 0), or with `before_id` the
    page before it (Load earlier: `more` says whether older rows exist, `cursor` is the next `before`).
    A modern cursor consists of the display position plus a stable durable ID.
    The newest row of a moved handoff can have a much older durable ID."""
    db_path = chief_home() / "state.db"
    messages: list[dict[str, Any]] = []
    if not session_key or not db_path.is_file():
        return {"sessionKey": session_key, "messages": messages, "lastId": after_id}
    try:
        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    except (sqlite3.Error, OSError) as exc:
        raise TranscriptUnavailable from exc
    conn.row_factory = sqlite3.Row
    cursor = after_id
    cursor_durable = 0
    older = False
    trimmed = False
    scanned_from = before_id
    scanned_durable = 0
    prior = conversation
    reset = False
    goal = None
    try:
        conn.execute("BEGIN")
        session_columns = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
        visible = " AND COALESCE(hidden, 0) = 0" if "hidden" in session_columns else ""
        if archive_for is not None:
            if not archive_for or not conn.execute(f"SELECT 1 FROM sessions WHERE id = ? AND session_key = ?{visible}", (session_key, archive_for)).fetchone():
                raise TranscriptUnavailable("Archive moved.")
            sid = session_key
        else:
            sid = _message_session_id(conn, session_key)
            if not sid or not conn.execute(f"SELECT 1 FROM sessions WHERE id = ? AND session_key = ?{visible}", (sid, session_key)).fetchone():
                return {"sessionKey": session_key, "messages": [], "lastId": 0, "goal": None, **({"reset": True} if prior or after_id else {})}
            if not before_id:
                goal = _session_goal(conn, sid)
        rewinds = 0
        if "rewind_count" in session_columns:
            record = conn.execute("SELECT rewind_count FROM sessions WHERE id = ?", (sid,)).fetchone()
            rewinds = int(record[0] or 0) if record else 0
        columns = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
        fetch = max(limit * 6, 240)
        indexed = _has_display_slots(conn, sid, columns)
        conversation = hashlib.sha256(f"{sid}:{rewinds}:{indexed}".encode()).hexdigest()[:20]
        reset = bool(prior and conversation != prior)
        if after_id and not before_id and not reset:
            if indexed:
                reset = not conn.execute(
                    f"SELECT 1 FROM messages WHERE session_id = ? AND display_order = ? AND {_displayed(conn)} LIMIT 1",
                    (sid, after_id),
                ).fetchone()
            else:
                reset = _taken_back(conn, after_id, sid)
        if reset:
            after_id = before_id = durable_id = scanned_from = cursor = 0
        rows, indexed, full, edge, native = _display_page(conn, sid, columns, after_id, before_id, durable_id, fetch, indexed)
        if native and after_id:
            cursor_durable = durable_id
        if indexed and rows and rows[0]["id"] <= 0:
            raise TranscriptUnavailable("Invalid display cursor")
        if not after_id:
            older = full
            if edge:
                scanned_from, scanned_durable = edge
            elif rows:
                scanned_from, scanned_durable = rows[0]["id"], rows[0].get("durable_id", 0)
        windows = []
        if not indexed and any(not row.get("message_uid") for row in rows):
            if before_id:
                windows = _all_replay_windows(conn, sid)
            elif window := _replay_window(conn, sid):
                windows = [window]
        # A compacted logical message keeps its UID even when its timestamp
        # changes. Probe the page's UIDs in a single pass on older stores.
        originals = {}
        uids = {r["message_uid"] for r in rows if r.get("message_uid")} if not indexed else set()
        if uids:
            active = "AND (active=1 OR compacted=1)" if "compacted" in columns else ""
            # Legacy SQLite builds may accept only 999 query parameters.
            keys = list(uids)
            for start in range(0, len(keys), 900):
                batch = keys[start : start + 900]
                originals.update(
                    conn.execute(
                        f"SELECT message_uid, MIN(id) FROM messages WHERE session_id = ? {active} "
                        f"AND message_uid IN ({','.join('?' for _ in batch)}) GROUP BY message_uid",
                        (sid, *batch),
                    )
                )
        for row in rows:
            if after_id and len(messages) >= limit:
                break
            cursor, cursor_durable = row["id"], row.get("durable_id", 0)
            role = str(row["role"] or "")
            if role in _SKIP_ROLES or not _visible_row(row):
                continue
            kind = str(row.get("display_kind") or "")
            props: dict[str, Any] = {}
            if cursor_durable:
                props["durableId"] = cursor_durable
            # A compaction copy of a row the reader has already seen: history, never a new reply.
            uid = row.get("message_uid")
            moved = after_id and row.get("durable_id", row["id"]) <= after_id < row["id"]
            replay = originals[uid] < row["id"] if uid in originals else any(start < row["id"] and (end is None or row["id"] < end) for start, end in windows)
            if moved or replay:
                props["replay"] = True
            if role == "tool":
                # A question the chief asked with `clarify`, and the owner's answer.
                from .chat_state import asked_from_tool_row

                asked = asked_from_tool_row(row.get("content"))
                if asked:
                    messages.append(
                        {
                            **props,
                            "id": row["id"],
                            "role": "assistant",
                            "content": "",
                            "timestamp": row.get("timestamp"),
                            "tools": [],
                            "attachments": [],
                            "asked": asked,
                        }
                    )
                    continue
                # A bot asking for a connection (Connect card), or a sign-in link from Hermes's own connectors.
                from .connections import connect_from_tool_row

                connect = connect_from_tool_row(row.get("content"))
                if connect:
                    messages.append(
                        {
                            **props,
                            "id": row["id"],
                            "role": "assistant",
                            "content": "",
                            "timestamp": row.get("timestamp"),
                            "tools": [],
                            "attachments": [],
                            "connect": connect,
                        }
                    )
                continue
            if role not in {"user", "assistant"}:
                continue
            names = _tool_names(row.get("tool_calls"))
            content, attachments = parse_message_content(row.get("content"), decoded=row.get("decoded", False))
            if role == "assistant" and not content.strip() and not attachments:
                content, attachments = _extract_media_from_text(_codex_final(row.get("codex_message_items")))
            if role == "user":
                # Sent while the chief worked: what the owner typed, not the frame around it.
                if kind == "steer":
                    content = _steer_text(row.get("content")) or content
                content = strip_agent_attachment_notes(strip_origin(content))
                # A scheduled job's message that Hermes copied into the conversation (`attach_to_session`,
                # the morning brief) keeps its context for Chief; the chat already shows it as a notice.
                if content.lstrip().startswith(_CRON_MIRROR):
                    continue
            # Files the bot sent may be shown wherever they are; a path written in anyone else's text is not
            # one (the owner's own uploads live in the app's inbound folder, which is served anyway).
            if role == "assistant":
                for att in attachments:
                    remember_media_path(str(att.get("path") or ""))
            if not content.strip() and not names and not attachments:
                continue
            item = {
                "id": row["id"],
                "role": role,
                "content": content,
                "timestamp": row.get("timestamp"),
                "tools": names,
                "attachments": attachments,
            }
            item.update(props)
            if row.get("message_uid"):
                item["uid"] = row["message_uid"]
            if kind == "steer" and role == "user":
                item["steered"] = True
            if kind == _REFUSED and role == "user":
                item["refused"] = {"notice": _refused_notice(row.get("display_metadata"))}
            # Hermes's closing line for a failed turn: the chat shows it as a quiet marker, never as a reply (nor reads
            # it aloud). 0.22.5 types it (`failed_turn`), and says why: a restart cut the turn off, or it didn't finish.
            if role == "assistant" and not names:
                from .chat_state import failed_turn_boundary, failed_turn_reason

                if kind == "failed_turn" or failed_turn_boundary(role, content):
                    item["failedTurn"] = True
                    if reason := failed_turn_reason(content):
                        item["failedReason"] = reason
            messages.append(item)
        if after_id:
            if edge and len(messages) < limit:
                cursor, cursor_durable = edge
            messages = messages[:limit]
        elif len(messages) > limit:
            older = True
            trimmed = True
            messages = messages[-limit:]
        # A native page excludes model-only rows, including trailing slots.
        # Advance over those only when the requested page is fully consumed.
        if indexed and not before_id and (not after_id or (not full and len(messages) < limit)):
            head = _display_head(conn, sid)
            if head > cursor:
                cursor, cursor_durable = head, 0
        if not after_id:
            if trimmed and messages:
                scanned_from = messages[0]["id"]
                scanned_durable = messages[0].get("durableId", 0)
            if not indexed and not older and not before_id:
                # Latest uses only active/refused rows. Load earlier includes compacted rows.
                if scanned_from:
                    older = bool(
                        conn.execute(
                            f"SELECT 1 FROM messages WHERE session_id = ? AND id < ? AND {_displayed(conn)} AND role IN ('user','assistant') LIMIT 1",
                            (sid, scanned_from),
                        ).fetchone()
                    )
    except Exception as exc:
        logger.debug("transcript query failed: %s", type(exc).__name__)
        raise TranscriptUnavailable from exc
    finally:
        conn.close()
    result = {"sessionKey": session_key, "conversationId": conversation, "messages": messages, "lastId": scanned_from if before_id else cursor}
    if not after_id:
        result.update(cursor=scanned_from, more=older)
        if scanned_durable:
            result["cursorDurableId"] = scanned_durable
    if reset:
        result["reset"] = True
    if before_id:
        return result
    if archive_for is None:
        result["goal"] = goal
    if cursor_durable:
        result["lastDurableId"] = cursor_durable
    return result


_NO_SUCH_BOT = "That bot isn't on the team any more."


def profile_peek(name: str) -> dict[str, Any]:
    if not PROFILE_ID_RE.match(name or ""):
        return {"ok": False, "error": _NO_SUCH_BOT}
    root = install_root()
    home = profiles_dir(root) / name
    if not home.is_dir() or not home.resolve().is_relative_to(profiles_dir(root).resolve()) or named_profile_is_deleted(home):
        return {"ok": False, "error": _NO_SUCH_BOT}
    cfg = load_yaml(home / "config.yaml")
    meta = load_yaml(home / "profile.yaml")
    skills_dir = home / "skills"
    skill_names: list[str] = []
    if skills_dir.is_dir():
        for md in sorted(skills_dir.rglob("SKILL.md")):
            skill_names.append(md.parent.name)
    toolsets = sublist(cfg, "toolsets")
    tools_block = subdict(cfg, "tools")
    listed = tools_block.get("enabled_toolsets")
    enabled = listed if isinstance(listed, list) else toolsets
    jobs = work_status()["jobs"]
    job = job_for_person(jobs, name)
    flavor = _roster_flavor(root).get(name, {})
    bots = (meta.get("ui_meta") or {}).get("hermes-bots") if isinstance(meta.get("ui_meta"), dict) else {}
    bots = bots if isinstance(bots, dict) else {}
    _, desc = _bot_identity(meta, bots, name)

    def read_md(rel: str) -> str:
        p = home / rel
        try:
            return p.read_text(encoding="utf-8") if p.is_file() and p.resolve().is_relative_to(home.resolve()) else ""
        except OSError:
            return ""

    return {
        "ok": True,
        "id": name,
        "soul": read_md("SOUL.md"),
        "memory": read_md("memories/MEMORY.md"),
        "userMemory": read_md("memories/USER.md"),
        "toolsets": [t for t in enabled if isinstance(t, str)],
        "skills": skill_names,
        "model": {key: value for key, value in subdict(cfg, "model").items() if key in ("provider", "default") and isinstance(value, str)},
        "description": desc,
        "job": job or None,
        "flavor": flavor,
        "setup": _setup_view(name, home),
    }


def _setup_view(name: str, home: Path) -> dict[str, Any] | None:
    """The drawer's birth facts (role_packs.setup_view); None for a bot without a mint record."""
    try:
        from . import role_packs

        return role_packs.setup_view(name, home)
    except Exception:
        logger.debug("peek: couldn't read %s's setup", name, exc_info=True)
        return None


def _approval_api():
    """Prefer the 1.0 package. Use the older location only when the package is absent."""
    loaded = sys.modules.get("approval.gate")
    if loaded is not None:
        return loaded
    try:
        from approval import gate
    except ModuleNotFoundError as exc:
        if exc.name != "approval":
            raise
        gate = sys.modules.get("tools.approval")
        if gate is None:
            from tools import approval as gate
    return gate


def approvals_available() -> bool:
    try:
        api = _approval_api()
        return callable(getattr(api, "get_pending_gateway_approval", None)) and (
            callable(getattr(api, "resolve_gateway_approval_card", None)) or callable(getattr(api, "resolve_gateway_approval", None))
        )
    except Exception:
        return False


def _card_ready(api: Any, session_key: str, pending: dict[str, Any]) -> bool:
    """The native card remains deny-only until its full command is presented."""
    if pending.get("card_deny_only", False) is not False:
        return False
    if not callable(getattr(api, "restrict_gateway_approval_card_to_deny", None)):
        # Older command-only resolvers have no separate native presentation gate.
        return not callable(getattr(api, "list_gateway_approval_authority", None)) or pending.get("card_deny_only") is False
    try:
        # Both distributed APIs copy only entry.data in their public snapshots.
        # The native hold is a separate attribute. Read the exact head under
        # the same lock as the card resolver without mutating or settling it.
        with api._lock:
            queue = api._gateway_queues.get(session_key)
            return bool(queue and queue[0].data == pending and queue[0].card_deny_only is False)
    except Exception:
        # Keep the denial action available if a native API changes shape.
        return False


def pending_approval(session_key: str) -> dict[str, Any] | None:
    """Oldest unresolved gateway exec approval for the bound Chief session."""
    if not session_key:
        return None
    try:
        api = _approval_api()
    except Exception:
        return None
    try:
        pending = api.get_pending_gateway_approval(session_key)
        if not pending and callable(getattr(api, "list_gateway_approvals", None)):
            items = api.list_gateway_approvals(session_key)
            pending = items[0] if items else None
        if not pending or not pending.get("request_id"):
            return None
        smart = bool(pending.get("smart_denied"))
        command = str(pending.get("command") or "")
        allow_once = (
            bool(command.strip()) and pending.get("allow_once", True) is True and not pending.get("deny_only") and _card_ready(api, session_key, pending)
        )
        # A plugin-rule command is a synthetic tool label. Even an intact-looking
        # mail preview cannot prove the exact payload or authorize future calls.
        pattern = str(pending.get("pattern_key") or "")
        single_action = pattern.startswith(("plugin_rule:chief:mail-", "plugin_rule:chief:calendar-invite", "plugin_rule:chief:file-share"))
        allow_session = allow_once and not smart and not single_action and pending.get("allow_session", True) is True
        allow_permanent = allow_session and pending.get("allow_permanent", True) is True
        return {
            "requestId": str(pending.get("request_id") or ""),
            "command": command,
            "reason": str(pending.get("description") or pending.get("reason") or ""),
            "patternKey": pattern,
            "allowOnce": allow_once,
            "allowPermanent": allow_permanent,
            "allowSession": allow_session,
        }
    except Exception:
        logger.debug("pending approval read failed", exc_info=True)
        return None


_DENY_REASON_MAX = 280  # Hermes keeps this much of a `/deny <reason>`


@contextlib.contextmanager
def _deny_reason(api: Any, session_key: str, request_id: str, reason: str):
    """Attach the owner's reason to the request while the card resolver answers it. That resolver (the one that checks
    who is answering) takes no reason, and `/deny <reason>` goes around it, so the reason is set on the pending entry
    under Hermes's own (re-entrant) lock, which the waiting tool call also needs before it can read the answer. A
    refusal leaves the entry as it was. Yields whether the reason goes with the answer."""
    lock, find = getattr(api, "_lock", None), getattr(api, "_entry_for_request", None)
    if not reason or lock is None or not callable(find):
        yield False
        return
    with lock:
        entry: Any = find(session_key, request_id)
        if entry is None or not hasattr(entry, "reason"):
            yield False
            return
        before, entry.reason = entry.reason, reason
        try:
            yield True
        finally:
            if getattr(entry, "result", None) is None:
                entry.reason = before


def resolve_approval(session_key: str, request_id: str, choice: str, *, actor=None, adapter=None, reason: str = "") -> dict[str, Any]:
    allowed = {"once", "session", "always", "deny"}
    if not request_id.strip():
        return {"ok": False, "error": "request ID required"}
    if choice not in allowed:
        return {"ok": False, "error": "bad choice"}
    if not session_key:
        return {"ok": False, "error": "no session bound"}
    try:
        pending = pending_approval(session_key)
        if not pending or pending["requestId"] != request_id:
            return {"ok": False, "error": "This approval is no longer pending."}
        flag = {"once": "allowOnce", "session": "allowSession", "always": "allowPermanent"}.get(choice)
        if flag and not pending[flag]:
            return {"ok": False, "error": "This approval does not allow that choice."}
        api = _approval_api()
        why = " ".join(str(reason or "").split())[:_DENY_REASON_MAX] if choice == "deny" else ""
        told = False
        card: Callable[..., int] | None = getattr(api, "resolve_gateway_approval_card", None)
        if callable(card):
            # Detect 0.23.0's three-argument card *before* calling. Newer
            # resolvers check deny-only state and actor policy under the same
            # lock. A refusal or exception must never reach a weaker resolver.
            signature = inspect.signature(card)
            try:
                signature.bind(session_key, choice, request_id, actor_id=actor, extra={})
            except TypeError:
                if hasattr(api, "list_gateway_approval_authority") or tuple(signature.parameters) != ("session_key", "choice", "request_id"):
                    return {"ok": False, "error": "Approval authorization is unavailable."}
                n = card(session_key, choice, request_id)
            else:
                extra = getattr(getattr(adapter, "config", None), "extra", None)
                if not actor or extra is None:
                    return {"ok": False, "error": "Approval identity is unavailable."}
                with _deny_reason(api, session_key, request_id, why) as told:
                    n = card(session_key, choice, request_id, actor_id=actor, extra=extra)
        elif hasattr(api, "list_gateway_approval_authority"):
            return {"ok": False, "error": "Approval authorization is unavailable."}
        else:
            n = api.resolve_gateway_approval(session_key, choice, request_id=request_id)
        if not n:
            return {"ok": False, "error": "Approval expired or was refused by Hermes."}
        return {"ok": True, "resolved": int(n), **({"reasonSent": told} if why else {})}
    except Exception:
        logger.warning("resolve approval failed")
        return {"ok": False, "error": "resolve failed"}


def avatar_bytes(name: str) -> tuple[bytes, str] | None:
    if not PROFILE_ID_RE.match(name or ""):
        return None
    home = profiles_dir() / name
    assets = home / "assets"
    types = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}
    for ext, mime in types.items():
        cand = assets / f"avatar.{ext}"
        if cand.is_file():
            return cand.read_bytes(), mime
    return None
