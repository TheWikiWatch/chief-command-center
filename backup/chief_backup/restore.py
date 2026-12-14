"""Restoring a .chiefbackup, in steps that can each be checked and undone.

1. `inspect`: what a backup holds and whether this app can restore it (a backup from a newer app can't).
2. `stage`: extract the chosen parts next to their targets (same drive, so the swap is a rename), refusing any
   path that would escape, and verify every file's SHA-256 against the manifest. Nothing live is touched.
   Both read an encrypted backup in place (crypto.DecryptedView): no decrypted copy is written anywhere.
3. `apply` (Chief stopped): a safety backup of what will be replaced, then a journaled swap. Each target is
   renamed to `<name>.before-restore-<time>` and the staged folder takes its place; every rename is in the
   journal, on disk, before it happens. A failure part-way rolls back; a crash part-way is rolled back by
   `recover` at the next start, from what is on disk. Known paths are remapped (OBSIDIAN_VAULT_PATH, WIKI_PATH,
   the Second Brain record and skill), secrets a backup left out are carried over from the current setup when
   they exist, and any other old absolute paths are listed for review.
4. `finish` (after Chief starts healthy) removes the old folders; `rollback` puts them back. A rollback renames
   the restored folders aside (`<name>.rolled-back-<time>`) and deletes them only once the old ones are back;
   until then the journal stays and the next start tries again.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import ntpath
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from collections.abc import Callable, Iterator

from . import archive, crypto

JOURNAL = "restore-journal.json"
# The journal as a rollback will need it, written beside it when a restore is applied while the disk still has room:
# rolling back then flips the state with a rename, which a full disk can't stop (the swap's own undo is renames only).
ROLLBACK_READY = "restore-journal.rollback.json"
_TEXT_REVIEW = ("config.yaml", "jobs.json", "cron.json")
_NOT_BACK = "The data from before the restore couldn't all be put back yet (a file in it may be open). Nothing was deleted; the next start tries again."
_NO_SPACE = "There isn't enough free space to put this backup in place, so nothing was changed. Free some space and try again."


def _disk_full(exc: BaseException) -> bool:
    return isinstance(exc, OSError) and (exc.errno == errno.ENOSPC or getattr(exc, "winerror", 0) in (39, 112))


class RestoreError(RuntimeError):
    pass


def _version_tuple(value: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", str(value or "0"))[:4]) or (0,)


@contextlib.contextmanager
def _open_zip(path: Path, passphrase: str) -> Iterator[zipfile.ZipFile]:
    """The backup's zip, read where it is: an encrypted one through its decryption, chunk by chunk."""
    if not path.is_file():
        raise RestoreError("That backup file wasn't found.")
    source = crypto.DecryptedView(path, passphrase) if crypto.is_encrypted(path) else open(path, "rb")
    try:
        try:
            zf = zipfile.ZipFile(source)
        except (zipfile.BadZipFile, OSError) as exc:
            raise RestoreError("This file isn't a Chief backup, or it is damaged.") from exc
        with zf:
            yield zf
    finally:
        source.close()


def _read_manifest(zf: zipfile.ZipFile) -> dict:
    try:
        manifest = json.loads(zf.read("manifest.json"))
    except crypto.CorruptBackup:
        raise
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise RestoreError("This file isn't a Chief backup, or it is damaged.") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != archive.FORMAT:
        raise RestoreError("This file isn't a Chief backup.")
    return manifest


def _compatibility(manifest: dict, app_version: str) -> str:
    if int(manifest.get("format_version", 0)) > archive.FORMAT_VERSION or _version_tuple(manifest.get("app_version", "0")) > _version_tuple(app_version):
        return "newer"
    return "ok"


def inspect(path: Path, passphrase: str = "", *, app_version: str = "0.0.0") -> dict:
    if not path.is_file():
        raise RestoreError("That backup file wasn't found.")
    if crypto.is_encrypted(path) and not passphrase:
        return {"ok": True, "encrypted": True, "needs_passphrase": True}
    with _open_zip(path, passphrase) as zf:
        manifest = _read_manifest(zf)
    compat = _compatibility(manifest, app_version)
    return {
        "ok": True,
        "encrypted": bool(manifest.get("encrypted")),
        "needs_passphrase": False,
        "compatible": compat == "ok",
        "problem": "" if compat == "ok" else f"This backup was made by a newer version of the app ({manifest.get('app_version')}). Update the app first.",
        "created": manifest.get("created"),
        "kind": manifest.get("kind"),
        "app_version": manifest.get("app_version"),
        "hermes_version": manifest.get("hermes_version"),
        "parts": manifest.get("parts", []),
        "secrets_included": bool(manifest.get("secrets_included")),
        "dropped_secrets": manifest.get("dropped_secrets", []),
        "summary": manifest.get("summary", {}),
        "source": {"second_brain": manifest.get("source", {}).get("second_brain", "")},
    }


# ---------------------------------------------------------------- stage


def _staging_for(target: Path) -> Path:
    return target.parent / f".{target.name}.chief-restore"


def _safe_rel(arc: str, prefix: str) -> PurePosixPath | None:
    if not arc.startswith(prefix + "/"):
        return None
    rel = PurePosixPath(arc[len(prefix) + 1 :])
    if not rel.parts or rel.is_absolute() or any(p in ("..", "") or ":" in p for p in rel.parts):
        raise RestoreError("The backup contains an unsafe path and was not restored.")
    return rel


def stage(
    path: Path,
    passphrase: str,
    *,
    parts: list[str],
    hermes_root: Path | None,
    app_dir: Path | None,
    second_brain: Path | None,
    current_second_brain: Path | None,
    state_dir: Path,
    app_version: str = "0.0.0",
) -> dict:
    archive.sweep(Path(tempfile.gettempdir()))  # decrypted copies that versions before this one left behind
    staged: dict[str, str] = {}
    try:
        with _open_zip(path, passphrase) as zf:
            manifest = _read_manifest(zf)
            if _compatibility(manifest, app_version) != "ok":
                raise RestoreError(f"This backup was made by a newer version of the app ({manifest.get('app_version')}). Update the app first.")
            parts = [p for p in archive.PARTS if p in parts and p in manifest.get("parts", [])]
            if not parts:
                raise RestoreError("Choose at least one part of the backup to restore.")
            targets: dict[str, Path] = {}
            if "setup" in parts:
                if not hermes_root:
                    raise RestoreError("Chief's data folder isn't known.")
                targets["hermes"] = hermes_root
                if app_dir:
                    targets["app"] = app_dir
            if "second-brain" in parts:
                if not second_brain:
                    raise RestoreError("Choose where the Second Brain should go.")
                same = current_second_brain and os.path.normcase(os.path.abspath(second_brain)) == os.path.normcase(os.path.abspath(current_second_brain))
                if second_brain.exists() and any(second_brain.iterdir()) and not same:
                    raise RestoreError("That folder already has files. Choose an empty or new folder, or your current Second Brain (it is backed up first).")
                targets["second-brain"] = second_brain
            expected = {f["path"]: f for f in manifest.get("files", [])}
            for key, target in targets.items():
                staging = _staging_for(target)
                if staging.exists():
                    shutil.rmtree(staging)
                staging.mkdir(parents=True)
                staged[key] = str(staging)
                prefix = {"hermes": "hermes", "app": "app", "second-brain": "second-brain"}[key]
                wanted = [arc for arc in expected if arc.startswith(prefix + "/")]
                for arc in wanted:
                    rel = _safe_rel(arc, prefix)
                    if rel is None:
                        continue
                    dest = staging / Path(*rel.parts)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    digest = hashlib.sha256()
                    try:
                        with zf.open(arc) as src, open(dest, "wb") as out:
                            for block in iter(lambda: src.read(1 << 20), b""):
                                digest.update(block)
                                out.write(block)
                    except KeyError:
                        raise RestoreError(f"The backup is missing {arc}; it wasn't restored.") from None
                    except RestoreError:
                        raise
                    except Exception as exc:  # BadZipFile, zlib.error, CRC errors, OSError
                        if _disk_full(exc):
                            raise RestoreError("There isn't enough free space to restore this backup.") from None
                        raise RestoreError("The backup is damaged; nothing was changed.") from None
                    if digest.hexdigest() != expected[arc]["sha256"]:
                        raise RestoreError(f"{arc} didn't match its checksum; nothing was changed.")
        state_dir.mkdir(parents=True, exist_ok=True)
        journal = {
            "state": "staged",
            "staged_at": time.time(),
            "parts": parts,
            "live_root": str(hermes_root) if hermes_root else "",
            "manifest": {k: v for k, v in manifest.items() if k != "files"},
            "targets": {k: str(v) for k, v in targets.items()},
            "staged": staged,
            "current_second_brain": str(current_second_brain) if current_second_brain else "",
            "app_version": app_version,  # the app that started it: only that version's next start undoes it
            "steps": [],
        }
        _write_journal(state_dir, journal)
        return {"ok": True, "parts": parts, "targets": journal["targets"], "files": len(expected)}
    except BaseException as exc:
        for folder in staged.values():
            shutil.rmtree(folder, ignore_errors=True)
        if _disk_full(exc):  # a folder or the journal, past the per-file check
            raise RestoreError("There isn't enough free space to restore this backup.") from None
        raise


def discard_staging(state_dir: Path) -> None:
    journal = _read_journal(state_dir)
    if journal and journal.get("state") == "staged":
        for folder in journal.get("staged", {}).values():
            shutil.rmtree(folder, ignore_errors=True)
        _forget(state_dir)


# ---------------------------------------------------------------- apply


def _write_journal(state_dir: Path, journal: dict, name: str = JOURNAL) -> None:
    """On the drive before it returns: every rename a restore makes is written here first, so whatever moment a crash
    or a power cut comes, the journal on disk names every folder that may have moved. Whole or not at all: a write cut
    short (a full disk) leaves the journal as it was and no temporary file beside it."""
    tmp = state_dir / (name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(journal, indent=1))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, state_dir / name)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    if os.name != "nt":  # elsewhere a rename lasts only once its folder is synced; NTFS logs it before the ones after it
        folder = os.open(state_dir, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)


def _forget(state_dir: Path) -> None:
    """The journal and the copy a rollback would have used: the restore is over (finished, rolled back or discarded)."""
    for name in (JOURNAL, ROLLBACK_READY, JOURNAL + ".tmp", ROLLBACK_READY + ".tmp"):
        (state_dir / name).unlink(missing_ok=True)


def _write_text_atomic(path: Path, text: str) -> None:
    """A config file rewritten whole or not at all: a full disk part-way leaves the old file, never half a new one."""
    tmp = path.with_name(path.name + ".chief-restore-tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _read_journal(state_dir: Path) -> dict | None:
    try:
        return json.loads((state_dir / JOURNAL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _same(a: str, b: str) -> bool:
    return bool(a and b) and os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def _under(value: str, root: str) -> bool:
    if not value or not root:
        return False
    v, r = os.path.normcase(os.path.normpath(value)), os.path.normcase(os.path.normpath(root))
    return v == r or v.startswith(r.rstrip("\\/") + os.sep)


def _swap_prefix(value: str, old: str, new: str) -> str:
    v = os.path.normpath(value)
    return new + v[len(os.path.normpath(old)) :]


_ENV_VALUE = re.compile(r"^(\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*)(.*?)\s*$")


def _env_read(text: str) -> dict[str, str]:
    values = {}
    for line in text.splitlines():
        m = _ENV_VALUE.match(line)
        if m:
            raw = m.group(3)
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
                raw = raw[1:-1].replace("\\\\", "\\") if raw[0] == '"' else raw[1:-1]
            values[m.group(2)] = raw
    return values


def _env_quote(value: str) -> str:
    if re.search(r"[\s#\"'\\]", value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def _env_set(text: str, name: str, value: str) -> str:
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        m = _ENV_VALUE.match(line)
        if m and m.group(2) == name:
            lines[i] = f"{name}={_env_quote(value)}\n"
            return "".join(lines)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    lines.append(f"{name}={_env_quote(value)}\n")
    return "".join(lines)


# The programs a Hermes gateway runs as (gateway.ts stillTheGateway).
_GATEWAY_PROGRAMS = ("python.exe", "pythonw.exe", "hermes.exe")
# A pid file is written just after its gateway starts; the slack covers a coarse clock.
_PID_FILE_SLACK = 60.0


def process_facts(pid: int) -> tuple[str, float] | None:
    """A live process's program (its file name, lower case) and when it started (seconds since the epoch), or None when
    the system won't say. Windows only (`OpenProcess` with the least access); elsewhere always None."""
    if sys.platform != "win32" or pid <= 0:
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    filetime = ctypes.POINTER(wintypes.FILETIME)
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE, filetime, filetime, filetime, filetime)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        name = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
            return None
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime  # 100 ns since 1601
        return ntpath.basename(name.value).lower(), (ticks - 116444736000000000) / 1e7
    finally:
        kernel32.CloseHandle(handle)


def still_the_gateway(
    pid: int,
    written: float,
    *,
    is_alive: Callable[[int], bool] | None = None,
    facts: Callable[[int], tuple[str, float] | None] | None = None,
) -> bool:
    """Whether the process a gateway.pid file names (written at `written`) is still that gateway. Windows reuses pids, so
    a stale file can name an unrelated program: one that isn't Python or Hermes, or that started after the file was
    written, isn't the gateway. When the system won't say what a live process is, it counts as the gateway: a restore
    never runs beside a gateway that might be real."""
    if not (is_alive or pid_alive)(pid):
        return False
    seen = (facts or process_facts)(pid)
    if seen is None:
        return True
    program, started = seen
    return program in _GATEWAY_PROGRAMS and started <= written + _PID_FILE_SLACK


def _gateway_running(hermes_root: Path, is_gateway: Callable[[int, float], bool]) -> bool:
    for pid_file in list(hermes_root.glob("gateway.pid")) + list(hermes_root.glob("profiles/*/gateway.pid")):
        try:
            text = pid_file.read_text(encoding="utf-8").strip()
            pid = int(json.loads(text).get("pid") if text.startswith("{") else text)
            written = pid_file.stat().st_mtime
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if is_gateway(pid, written):
            return True
    return False


pid_alive = archive.pid_alive


def apply(
    state_dir: Path,
    *,
    safety_dir: Path,
    app_version: str = "0.0.0",
    is_gateway: Callable[[int, float], bool] = still_the_gateway,
    hooks: dict[str, Callable[[], None]] | None = None,
    keep_local: bool = False,
) -> dict:
    journal = _read_journal(state_dir)
    if not journal or journal.get("state") != "staged":
        raise RestoreError("There is no staged restore to apply.")
    # Going back to the engine before an update on the same PC: the folders a backup leaves out (uploads and other
    # caches, logs, npm installs) are carried over from the setup being replaced instead of being lost with it.
    journal["keep_local"] = bool(keep_local)
    targets = {k: Path(v) for k, v in journal["targets"].items()}
    manifest = journal["manifest"]
    hermes_root = targets.get("hermes")
    live_root = Path(journal["live_root"]) if journal.get("live_root") else None
    if live_root and live_root.exists() and _gateway_running(live_root, is_gateway):
        raise RestoreError("Chief is still running. Stop it before restoring.")

    # 1. Safety backup of everything that will be replaced (kept locally, secrets included, unencrypted, like the live data).
    safety_parts = []
    if hermes_root and hermes_root.is_dir():
        safety_parts.append("setup")
    brain_target = targets.get("second-brain")
    replacing_brain = bool(brain_target and brain_target.exists() and any(brain_target.iterdir()))
    if replacing_brain:
        safety_parts.append("second-brain")
    safety = None
    if safety_parts:
        safety = archive.create(
            safety_dir,
            parts=safety_parts,
            hermes_root=hermes_root,
            app_dir=targets.get("app"),
            second_brain=brain_target if replacing_brain else None,
            kind="safety",
            app_version=app_version,
            secrets_plain=True,
        )
    journal["safety_backup"] = safety["path"] if safety else ""

    # 2. The swap. A step's renames are in the journal on disk before either happens; what a crash between them left
    # is read from the disk itself (`_roll_back_steps`).
    stamp = time.strftime("%Y%m%d-%H%M%S")
    journal["state"] = "swapping"
    journal["steps"] = []
    try:
        _write_journal(state_dir, journal)
        for key, target in targets.items():
            staged = Path(journal["staged"][key])
            previous = target.parent / f"{target.name}.before-restore-{stamp}"
            aside = target.parent / f"{target.name}.rolled-back-{stamp}"
            step = {
                "key": key,
                "target": str(target),
                "previous": str(previous),
                "aside": str(aside),
                "had_old": target.exists(),
                "moved_old": False,
                "moved_new": False,
            }
            journal["steps"].append(step)
            _write_journal(state_dir, journal)
            if step["had_old"]:
                _replace_patiently(target, previous)
                step["moved_old"] = True
            if hooks and hooks.get(f"after_old:{key}"):
                hooks[f"after_old:{key}"]()
            target.parent.mkdir(parents=True, exist_ok=True)
            _replace_patiently(staged, target)
            step["moved_new"] = True
        _write_journal(state_dir, journal)

        # 3. Carry this PC's own pieces across, remap known paths, carry secrets over, list the rest for review. Still
        # "swapping" on disk until the end: a failure here (a full disk) rolls the whole swap back like one above.
        _carry_machine_local(journal, lambda: _write_journal(state_dir, journal))
        _write_journal(state_dir, journal)
        report = _remap(journal, manifest)
        journal["report"] = report
        _write_journal(state_dir, {**journal, "state": "rolling-back"}, ROLLBACK_READY)
        journal["state"] = "applied"
        _write_journal(state_dir, journal)
    except BaseException as exc:
        journal["state"] = "swapping"
        (state_dir / ROLLBACK_READY).unlink(missing_ok=True)
        if not _roll_back_steps(journal):
            raise RestoreError(_NOT_BACK) from None  # the journal on disk still says "swapping": the next start goes on
        journal["state"] = "rolled-back"
        with contextlib.suppress(OSError):  # a full disk: the journal still says "swapping", and recover finds it all back
            _write_journal(state_dir, journal)
        if _disk_full(exc):
            raise RestoreError(_NO_SPACE) from None
        raise
    return {"ok": True, "parts": journal["parts"], "safety_backup": journal["safety_backup"], **report}


def _carry_machine_local(journal: dict, save: Callable[[], None]) -> None:
    """Launchers, install records and the speech model aren't in a backup; on the same PC they move into the
    restored Hermes root (and back on rollback). Each move is saved in the journal before it is made."""
    for step in journal.get("steps", []):
        if step["key"] != "hermes" or not step.get("moved_old"):
            continue
        old, new = Path(step["previous"]), Path(step["target"])
        pairs = [(old / name, new / name) for name in archive.MACHINE_LOCAL_ROOT]
        for profile in (old / "profiles").glob("*") if (old / "profiles").is_dir() else []:
            if (new / "profiles" / profile.name).is_dir():
                pairs += [(profile / name, new / "profiles" / profile.name / name) for name in archive.MACHINE_LOCAL_PROFILE]
        if journal.get("keep_local"):
            pairs += _left_out_folders(old, new)
        carried = step.setdefault("carried", [])
        for src, dst in pairs:
            if src.exists() and not dst.exists():
                carried.append([str(src), str(dst)])
                save()
                os.replace(src, dst)


# Left-out folders that are not carried on an engine return: the gateway's own runtime state belongs to the engine
# that wrote it, and bytecode is rebuilt.
_NOT_CARRIED = {"runtime", "__pycache__"}


def _left_out_folders(old: Path, new: Path) -> list[tuple[Path, Path]]:
    """(old, new) for every folder a backup leaves out (archive._SKIP_DIRS) under the replaced Hermes root, where the
    restored root has its parent folder but not the folder itself. Never files: a database's -wal or -shm from the
    newer engine must not sit next to the older database."""
    pairs: list[tuple[Path, Path]] = []
    for folder, dirs, _files in os.walk(old):
        rel = Path(folder).relative_to(old)
        for name in list(dirs):
            if name in archive._SKIP_DIRS:
                dirs.remove(name)
                if name not in _NOT_CARRIED and (new / rel).is_dir() and not (new / rel / name).exists():
                    pairs.append((old / rel / name, new / rel / name))
            elif not (new / rel / name).is_dir():
                dirs.remove(name)  # nothing restored there to carry into
    return pairs


def _settle(journal: dict) -> None:
    """A journal from an earlier version doesn't say whether each target had a folder before the restore. Work it out
    once, from the disk, before anything moves, and keep it in the journal: a rollback cut short then resumes from the
    same facts instead of reading its own half-done renames as the restore's."""
    for step in journal.get("steps", []):
        target, previous = Path(step["target"]), Path(step["previous"])
        step.setdefault("had_old", bool(step.get("moved_old")) or previous.exists() or (target.exists() and not step.get("moved_new")))
        step.setdefault("aside", str(previous.with_name(previous.name.replace(".before-restore-", ".rolled-back-", 1))))


# Windows refuses to rename a folder while another program (a virus scanner indexing a freshly unpacked backup, say)
# has a file in it open. That passes: going back to the pre-update backup once failed with PermissionError on
# its first try and succeeded three minutes later. The swap waits for it, about three minutes in all, before giving up.
_RENAME_WAITS = (0.5, 1.0, 2.0, 4.0, 8.0, 15.0, 30.0, 30.0, 30.0, 30.0, 30.0)
_sleep = time.sleep


def _replace_patiently(src: Path, dst: Path) -> None:
    """os.replace, retried while Windows says a file in the folder is in use; anything else, or still in use after
    every wait, raises as before (and the swap rolls back)."""
    for wait in (*_RENAME_WAITS, None):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if wait is None or not Path(src).exists() or Path(dst).exists():
                raise
            _sleep(wait)


def _is_back(step: dict) -> bool:
    """The target holds what it held before the restore: its old folder back in place, or nothing if it had none."""
    target, previous = Path(step["target"]), Path(step["previous"])
    return (target.exists() and not previous.exists()) if step["had_old"] else not target.exists()


def _undo(step: dict) -> None:
    if _is_back(step):  # never moved, or already put back by a rollback that stopped before forgetting its journal
        return
    target, previous, aside = Path(step["target"]), Path(step["previous"]), Path(step["aside"])
    for src, dst in reversed(step.get("carried", [])):
        if Path(dst).exists() and not Path(src).exists():
            os.replace(dst, src)
    if target.exists():
        os.replace(target, aside)  # the restored data: kept, not deleted, until the old data is back
    if step["had_old"]:
        try:
            os.replace(previous, target)
        except OSError:
            if aside.exists() and not target.exists():
                os.replace(aside, target)  # never leave the target empty
            raise


def _roll_back_steps(journal: dict) -> bool:
    """Undo a swap from what is on disk, newest step first. True only once every target verifiably holds its data from
    before the restore again; then the set-aside and staged folders go. Until then nothing is deleted."""
    steps = journal.get("steps", [])
    for step in reversed(steps):
        try:
            _undo(step)
        except OSError:
            continue  # judged below, from the disk
    if not all(_is_back(step) for step in steps):
        return False
    for step in steps:
        shutil.rmtree(step["aside"], ignore_errors=True)
    for folder in journal.get("staged", {}).values():
        shutil.rmtree(folder, ignore_errors=True)
    return True


def _remap(journal: dict, manifest: dict) -> dict:
    targets = journal["targets"]
    source = manifest.get("source", {})
    setup_restored = "hermes" in targets
    root = journal.get("live_root") or ""
    # The Hermes config now on disk names the backup's Second Brain (setup restored) or the current one.
    old_brain = source.get("second_brain", "") if setup_restored else journal.get("current_second_brain", "")
    new_brain = targets.get("second-brain") or journal.get("current_second_brain") or ""
    remapped: list[str] = []
    review: list[dict] = []
    missing: list[str] = []
    env_roots = [Path(root)] if root and Path(root).is_dir() else []
    for base in env_roots:
        for env_file in [base / ".env", *base.glob("profiles/*/.env")]:
            if not env_file.is_file():
                continue
            text = env_file.read_text(encoding="utf-8")
            values = _env_read(text)
            changed = False
            for name in ("OBSIDIAN_VAULT_PATH", "WIKI_PATH"):
                value = values.get(name, "")
                if value and new_brain and old_brain and _under(value, old_brain) and not _under(value, new_brain):
                    text = _env_set(text, name, _swap_prefix(value, old_brain, new_brain))
                    remapped.append(f"{env_file.relative_to(base).as_posix()}: {name}")
                    changed = True
            # Secrets the backup left out: carry them over from the setup being replaced, if it had them.
            previous_env = _previous_path(journal, "hermes", env_file)
            if previous_env and previous_env.is_file() and not manifest.get("secrets_included"):
                old_values = _env_read(previous_env.read_text(encoding="utf-8"))
                for name, value in old_values.items():
                    if archive.is_secret_env_name(name) and name not in values and value:
                        text = _env_set(text, name, value)
                        changed = True
            if changed:
                _write_text_atomic(env_file, text)
            final_values = _env_read(text)
            for name in manifest.get("dropped_secrets", []) if setup_restored else []:
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) and name not in final_values and name not in missing:
                    missing.append(name)
        # Second Brain record and skill.
        for record in base.glob("profiles/*/second_brain.json"):
            try:
                data = json.loads(record.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if old_brain and new_brain and _same(data.get("path", ""), old_brain) and not _same(old_brain, new_brain):
                data["path"] = new_brain
                _write_text_atomic(record, json.dumps(data, indent=2))
                remapped.append(f"{record.relative_to(base).as_posix()}: path")
        for skill in base.glob("profiles/*/skills/note-taking/second-brain/SKILL.md"):
            text = skill.read_text(encoding="utf-8")
            if old_brain and new_brain and old_brain in text and not _same(old_brain, new_brain):
                _write_text_atomic(skill, text.replace(old_brain, new_brain))
                remapped.append(f"{skill.relative_to(base).as_posix()}: Second Brain path")
        # Anything else that still names the old locations is listed, never rewritten.
        if not setup_restored:
            continue
        olds = [p for p in (source.get("hermes_root", ""), source.get("home", ""), old_brain) if p]
        news = [root, new_brain, str(Path.home())]
        stale = [o for o in olds if not any(_same(o, n) for n in news)]
        if stale:
            for path in base.rglob("*"):
                if path.is_file() and (path.name in _TEXT_REVIEW or path.suffix in (".yaml", ".yml")) and path.stat().st_size < 2_000_000:
                    try:
                        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                    except OSError:
                        continue
                    for number, line in enumerate(lines, 1):
                        if any(o.lower() in line.lower() or o.replace("\\", "/").lower() in line.lower() for o in stale):
                            review.append({"file": path.relative_to(base).as_posix(), "line": number, "text": line.strip()[:200]})
    return {"remapped": remapped, "review": review[:200], "missing_secrets": missing}


def _previous_path(journal: dict, key: str, now: Path) -> Path | None:
    for step in journal.get("steps", []):
        if step["key"] == key and step.get("moved_old"):
            rel = now.relative_to(step["target"])
            return Path(step["previous"]) / rel
    return None


# ---------------------------------------------------------------- after apply


def finish(state_dir: Path) -> dict:
    journal = _read_journal(state_dir)
    if not journal or journal.get("state") != "applied":
        return {"ok": True, "finished": False}
    for step in journal.get("steps", []):
        shutil.rmtree(step["previous"], ignore_errors=True)
    _forget(state_dir)
    return {"ok": True, "finished": True}


def rollback(state_dir: Path) -> dict:
    journal = _read_journal(state_dir)
    if not journal or journal.get("state") not in ("applied", "swapping", "rolling-back"):
        return {"ok": True, "rolled_back": False}
    # Recorded first: a rollback cut short is finished by `recover` at the next start, never taken for a done restore.
    _mark_rolling_back(state_dir, journal)
    if not _roll_back_steps(journal):
        return {"ok": False, "rolled_back": False, "error": _NOT_BACK}
    _forget(state_dir)
    return {"ok": True, "rolled_back": True}


def _mark_rolling_back(state_dir: Path, journal: dict) -> None:
    """The journal on disk says "rolling-back" (or "swapping": the same to `recover`) before anything moves back, without
    writing a byte when it can: an applied restore's copy made for this is renamed into place, and a journal that
    already says so is left as it is. Only a journal an earlier version wrote (`_settle` adds to it) is written."""
    was = journal.get("state")
    settled = json.dumps(journal, sort_keys=True)
    _settle(journal)
    added = json.dumps(journal, sort_keys=True) != settled
    journal["state"] = "rolling-back"
    ready = state_dir / ROLLBACK_READY
    if was == "applied" and not added and ready.is_file():
        os.replace(ready, state_dir / JOURNAL)
    elif was == "applied" or added:
        _write_journal(state_dir, journal)


def recover(state_dir: Path) -> dict:
    """At start-up: a restore interrupted mid-swap (or mid-rollback) is rolled back; a staged one is discarded."""
    if state_dir.is_dir():
        _sweep_undone(state_dir)
    journal = _read_journal(state_dir)
    if not journal:
        return {"ok": True, "action": "none"}
    state = journal.get("state")
    if state in ("swapping", "rolling-back"):
        _mark_rolling_back(state_dir, journal)
        if not _roll_back_steps(journal):
            return {"ok": False, "action": "rollback-failed", "error": _NOT_BACK}
        _forget(state_dir)
        return {"ok": True, "action": "rolled-back"}
    if state == "staged":
        discard_staging(state_dir)
        return {"ok": True, "action": "discarded-staging"}
    if state == "applied":
        return {"ok": True, "action": "awaiting-finish"}
    _forget(state_dir)
    return {"ok": True, "action": "cleared"}


# ---------------------------------------------------------------- undone at the next start (engine return)

UNDONE = "restore-journal.undone-"
_UNFINISHED = ("swapping", "rolling-back", "applied")
_DAMAGED = "An earlier attempt to go back to an older version didn't finish, and what it wrote down doesn't match what is on disk, so nothing was changed."
_HELD = "Your data from before going back couldn't all be put back yet (a file in it may be open). Nothing was deleted; try again."


class Damaged(RestoreError):
    pass


def _check_unfinished(state_dir: Path, hermes_root: Path, app_version: str) -> dict:
    """The journal of an engine return this app version left unfinished, checked against the disk before anything moves.
    Anything that doesn't fit exactly (another version's journal, a damaged one, folders that aren't where it says)
    raises Damaged: the next start never guesses. apps/desktop/src/engine-return.ts `journalProblem` checks the same."""
    try:
        journal = json.loads((state_dir / JOURNAL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Damaged(_DAMAGED) from None
    if not isinstance(journal, dict):
        raise Damaged(_DAMAGED)
    state = journal.get("state")
    if state in ("staged", "rolled-back"):
        return journal
    root = str(hermes_root)
    name, parent = Path(root).name, str(Path(root).parent)
    targets, staged, steps = journal.get("targets"), journal.get("staged"), journal.get("steps")
    fits = (
        state in _UNFINISHED
        and journal.get("app_version") == app_version
        and isinstance(targets, dict)
        and list(targets) == ["hermes"]
        and _same(str(targets["hermes"]), root)
        and _same(str(journal.get("live_root") or ""), root)
        and isinstance(staged, dict)
        and set(staged) <= {"hermes"}
        and all(_same(str(v), str(_staging_for(Path(root)))) for v in staged.values())
        and isinstance(steps, list)
        and len(steps) <= 1
    )
    if fits and state == "applied":
        fits = (state_dir / ROLLBACK_READY).is_file()
    for step in steps if fits and isinstance(steps, list) else []:
        previous = str(step.get("previous", "")) if isinstance(step, dict) else ""
        stamp = re.fullmatch(re.escape(name) + r"\.before-restore-(\d{8}-\d{6})", Path(previous).name)
        carried = step.get("carried", []) if isinstance(step, dict) else None
        fits = (
            isinstance(step, dict)
            and step.get("key") == "hermes"
            and _same(str(step.get("target", "")), root)
            and stamp is not None
            and _same(str(Path(previous).parent), parent)
            and _same(str(step.get("aside", "")), str(Path(parent) / f"{name}.rolled-back-{stamp.group(1)}"))
            and step.get("had_old") is True
            and isinstance(carried, list)
            and all(isinstance(c, list) and len(c) == 2 and _under(str(c[0]), previous) and _under(str(c[1]), root) for c in carried)
        )
        if fits:
            target, old, aside = Path(root), Path(previous), Path(str(step["aside"]))
            # The data is somewhere it names, and never in all three places (that isn't a state a swap or its undo leaves).
            fits = (target.exists() or old.exists()) and not (target.exists() and old.exists() and aside.exists())
        if not fits:
            break
    if not fits:
        raise Damaged(_DAMAGED)
    return journal


def undo_at_start(state_dir: Path, *, hermes_root: Path, app_version: str, check: bool = False) -> dict:
    """At the start of the version that began an engine return it never finished (the app closed or the PC lost power
    part-way): its data goes back exactly as it was, by renames only. Nothing is deleted here: the restored folder
    stays beside the data as `<root>.rolled-back-<time>` and the journal as `restore-journal.undone-<time>.json`, and
    the next `recover` (the next Go back) clears them. A journal that is staged or rolled back is left alone."""
    if not (state_dir / JOURNAL).is_file():
        return {"ok": True, "action": "none"}
    journal = _check_unfinished(state_dir, hermes_root, app_version)
    if journal.get("state") not in _UNFINISHED:
        return {"ok": True, "action": "none", "state": journal.get("state")}
    if check:
        return {"ok": True, "action": "undo", "state": journal["state"]}
    if journal["state"] == "applied":  # recorded first, by a rename: an undo cut short is never taken for a done return
        os.replace(state_dir / ROLLBACK_READY, state_dir / JOURNAL)
    steps = journal.get("steps", [])
    for step in reversed(steps):
        try:
            _undo(step)
        except OSError:
            continue  # judged below, from the disk
    if not all(_is_back(step) for step in steps):
        return {"ok": False, "action": "held", "error": _HELD}
    os.replace(state_dir / JOURNAL, state_dir / f"{UNDONE}{time.strftime('%Y%m%d-%H%M%S')}.json")
    left = [p for p in [s["aside"] for s in steps] + list(journal.get("staged", {}).values()) if Path(p).exists()]
    return {"ok": True, "action": "undone", "left": left}


def _sweep_undone(state_dir: Path) -> None:
    """What an undo at the start left beside the data (the restored copy, a staged folder): deleted by the next
    `recover` once its data is verifiably back in place."""
    for record in sorted(state_dir.glob(f"{UNDONE}*.json")):
        try:
            journal = json.loads(record.read_text(encoding="utf-8"))
            steps = journal.get("steps", [])
            if not all(Path(s["target"]).exists() for s in steps):
                continue
            for folder in [s["aside"] for s in steps] + list(journal.get("staged", {}).values()):
                shutil.rmtree(folder, ignore_errors=True)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        record.unlink(missing_ok=True)
