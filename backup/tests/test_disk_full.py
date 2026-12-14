"""A full disk ("no space left on device") at every point where going back to the engine before an update writes bytes.

The engine return (apps/desktop/src/engine-return.ts) sends the engine `recover`, `stage`, `apply --keep-local`, then
`finish` once Windows has the older package, `rollback` when it refuses it, and `recover` after a failed stage or apply.
These tests send the same commands through the command line, with a disk that fills up part-way through one write and
stays full for everything after it (the owner hasn't freed anything yet). Whatever happens, the Hermes folder ends as
exactly the data from before the update (the return went through) or exactly the newer data, untouched; a safety
backup that exists is whole and opens; and once recovery has run, nothing staged, set aside or half-written is left.

Run: python -B -m unittest discover -s backup/tests
"""

from __future__ import annotations

import builtins
import contextlib
import errno
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from chief_backup import archive, restore  # noqa: E402
from chief_backup.__main__ import main as cli  # noqa: E402

_real_open = io.open
_real_replace = os.replace


def _no_space() -> OSError:
    return OSError(errno.ENOSPC, "No space left on device")


class Disk:
    """Writes go through until the write `when` picks has put `room` bytes down; from then on every write fails with
    ENOSPC until `free()`. `when(path, n)`: n counts the files opened for writing that matched so far (1 = the first)."""

    def __init__(self) -> None:
        self.full = False
        self.when: Callable[[str, int], bool] | None = None
        self.match: Callable[[str], bool] = lambda path: False
        self.room = 0
        self.seen = 0
        self.tripped_at = ""

    def arm(self, match: Callable[[str], bool], room: int = 0, nth: int = 1) -> None:
        self.match, self.room, self.seen, self.full = match, room, 0, False
        self.when = lambda path, n: n == nth

    def free(self) -> None:
        self.full, self.when = False, None

    def open(self, file, mode="r", *args, **kwargs):
        handle = _real_open(file, mode, *args, **kwargs)
        if not any(c in mode for c in "wax+"):
            return handle
        path = os.fspath(file) if not isinstance(file, int) else ""
        counted = False
        if self.when and self.match(path):
            self.seen += 1
            counted = self.when(path, self.seen)
        return _Filling(self, handle, counted, path)

    @contextlib.contextmanager
    def installed(self) -> Iterator[Disk]:
        with mock.patch.object(builtins, "open", self.open), mock.patch.object(io, "open", self.open):
            yield self


class _Filling:
    """A file being written on a `Disk`."""

    def __init__(self, disk: Disk, handle, counted: bool, path: str) -> None:
        self._disk, self._handle, self._counted, self._path = disk, handle, counted, path

    def write(self, data):
        disk = self._disk
        if disk.full:
            raise _no_space()
        if self._counted:
            if len(data) > disk.room:
                if disk.room:
                    self._handle.write(data[: disk.room])  # part of it reaches the disk, then the disk is full
                disk.full, disk.tripped_at = True, self._path
                raise _no_space()
            disk.room -= len(data)
        return self._handle.write(data)

    def __getattr__(self, name):
        return getattr(self._handle, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self._handle.close()

    def __iter__(self):
        return iter(self._handle)


def tree(root: Path) -> dict[str, str]:
    """Every folder and file under `root`, files by their SHA-256: two trees are the same data when these are equal."""
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for folder, dirs, files in os.walk(root):
        rel = Path(folder).relative_to(root).as_posix()
        for name in dirs:
            out[f"{rel}/{name}/"] = "dir"
        for name in files:
            with _real_open(Path(folder) / name, "rb") as handle:
                out[f"{rel}/{name}"] = hashlib.sha256(handle.read()).hexdigest()
    return out


def run(*argv: str) -> dict:
    """One engine command, as the app runs it: its JSON answer."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli(list(argv))
    return json.loads(out.getvalue())


def make_before(hermes: Path) -> None:
    """The setup as 0.1.56 left it: a profile, a database, secrets, this PC's own pieces and folders a backup leaves out."""
    chief = hermes / "profiles" / "chief"
    for folder in ("memories", "cache/inbound", "logs", "models/faster-whisper-base"):
        (chief / folder).mkdir(parents=True, exist_ok=True)
    (hermes / "bin").mkdir(parents=True)
    (hermes / "node_modules" / "pkg").mkdir(parents=True)
    (chief / "SOUL.md").write_text("before the update\n", encoding="utf-8")
    (chief / "config.yaml").write_text("model: old\n", encoding="utf-8")
    (chief / ".env").write_text("OPENROUTER_API_KEY=synthetic-openrouter-value\nCHIEF_DASHBOARD_PORT=7790\n", encoding="utf-8")
    (chief / "auth.json").write_text('{"token": "synthetic"}', encoding="utf-8")
    # Big enough that a disk filling up mid-way catches a file half-written.
    (chief / "memories" / "MEMORY.md").write_text("".join(f"memory line {i}\n" for i in range(20000)), encoding="utf-8")
    (chief / "cache" / "inbound" / "photo.jpg").write_bytes(b"a photo")
    (chief / "logs" / "gateway.log").write_text("log\n", encoding="utf-8")
    (chief / "models" / "faster-whisper-base" / "model.bin").write_bytes(b"m" * 1000)
    (hermes / "bin" / "hermes.cmd").write_text("@echo off\n", encoding="utf-8")
    (hermes / "node_modules" / "pkg" / "index.js").write_text("module\n", encoding="utf-8")
    db = sqlite3.connect(chief / "state.db")
    db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, body TEXT)")
    db.executemany("INSERT INTO messages (body) VALUES (?)", [(f"message {i}",) for i in range(200)])
    db.commit()
    db.close()


def migrate(hermes: Path) -> None:
    """What the newer Hermes did to it on its first start, and what was written since."""
    chief = hermes / "profiles" / "chief"
    (chief / "config.yaml").write_text("model: new\nschema: 35\n", encoding="utf-8")
    (chief / "SOUL.md").write_text("after the update\n", encoding="utf-8")
    (chief / "after.md").write_text("a conversation after the update\n", encoding="utf-8")
    (chief / "cache" / "inbound" / "later.jpg").write_bytes(b"a photo after the update")
    (chief / "runtime").mkdir()
    (chief / "runtime" / "seal.json").write_text("newer engine's runtime", encoding="utf-8")
    db = sqlite3.connect(chief / "state.db")
    db.execute("ALTER TABLE messages ADD COLUMN schema INTEGER DEFAULT 35")
    db.executemany("INSERT INTO messages (body) VALUES (?)", [(f"newer message {i}",) for i in range(200)])
    db.commit()
    db.close()


class DiskFullGoingBack(unittest.TestCase):
    golden: Path
    golden_plain: Path
    ref_old: dict[str, str]
    ref_new: dict[str, str]
    journal_writes: int

    @classmethod
    def setUpClass(cls) -> None:
        cls.base = Path(tempfile.mkdtemp(prefix="chief-disk-full-"))
        # The PC after 0.1.58's first start: the pre-update backup (local: secrets in the clear, as the app makes it),
        # then the migration. A second one whose backup left the secrets out, so the restore has config files to rewrite.
        cls.golden = cls.base / "golden"
        cls.golden_plain = cls.base / "golden-plain"
        for pc, local in ((cls.golden, True), (cls.golden_plain, False)):
            make_before(pc / "hermes")
            archive.create(pc / "backups", parts=["setup"], hermes_root=pc / "hermes", kind="pre-update", app_version="0.1.58", secrets_plain=local)
            migrate(pc / "hermes")
        cls.ref_new = tree(cls.golden / "hermes")
        # The return, undisturbed, on a copy: the data it ends with is the 0.1.56 reference.
        ref = cls.base / "ref"
        shutil.copytree(cls.golden, ref)
        counter = Disk()
        counter.arm(lambda p: p.endswith(restore.JOURNAL + ".tmp"), room=10**12, nth=0)
        with counter.installed():
            assert cls.go_back(ref) == "applied"
        cls.journal_writes = counter.seen  # every journal write of an apply (stage writes one before it)
        assert run("finish", "--state-dir", str(ref / "state"))["finished"]
        cls.ref_old = tree(ref / "hermes")
        assert cls.ref_old != cls.ref_new

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.base, ignore_errors=True)

    def setUp(self) -> None:
        self.disk = Disk()
        self.cases: list[Path] = []

    def pc(self, golden: Path | None = None) -> Path:
        case = self.base / f"case-{len(list(self.base.glob('case-*')))}"
        shutil.copytree(golden or self.golden, case)
        return case

    @staticmethod
    def go_back(pc: Path) -> str:
        """The engine's part of engine-return.ts: "staging-failed", "apply-failed" (each followed by the app's `recover`),
        or "applied". The disk stays as the test left it throughout."""
        (archive_file,) = (pc / "backups").glob("*.chiefbackup")
        state = str(pc / "state")
        assert run("recover", "--state-dir", state)["ok"]
        staged = run(
            "stage", "--file", str(archive_file), "--parts", "setup", "--state-dir", state, "--hermes-root", str(pc / "hermes"), "--app-version", "0.1.58"
        )
        if not staged["ok"]:
            run("recover", "--state-dir", state)
            return "staging-failed"
        applied = run("apply", "--state-dir", state, "--safety-dir", str(pc / "safety"), "--app-version", "0.1.58", "--keep-local")
        if not applied["ok"]:
            run("recover", "--state-dir", state)
            return "apply-failed"
        return "applied"

    def assert_end(self, pc: Path, data: str, newer: dict[str, str] | None = None) -> None:
        """The Hermes folder is one whole version; safety backups are whole and open; nothing half-done is left."""
        now = tree(pc / "hermes")
        if data == "newer":
            self.assertEqual(now, newer or self.ref_new, "not the untouched newer data")
        else:
            self.assertEqual(now, self.ref_old, "not the data from before the update")
        marks = (".chief-restore", ".before-restore-", ".rolled-back-", "chief-restore-tmp", ".partial", ".tmp")
        left = [str(p.relative_to(pc)) for p in pc.rglob("*") if any(m in p.name for m in marks)]
        left += [p.name for p in pc.iterdir() if p.name.startswith("chief-backup-")]  # database snapshot folders
        self.assertEqual(left, [], "left behind")
        state = pc / "state"
        self.assertEqual(sorted(p.name for p in state.iterdir()) if state.exists() else [], [], "journal left behind")
        safety = pc / "safety"
        listed = run("list", "--dest", str(safety))["backups"] if safety.exists() else []
        on_disk = sorted(p.name for p in safety.iterdir()) if safety.exists() else []
        self.assertEqual(sorted(b["name"] for b in listed), on_disk)  # nothing there that isn't a listed backup
        for backup in listed:
            archive._verify_zip(Path(backup["path"]))  # whole: every file against its checksum
            self.assertTrue(restore.inspect(Path(backup["path"]), app_version="0.1.58")["compatible"])

    def full_disk_then_free(self, pc: Path, expect: str, data: str, *, golden: Path | None = None) -> None:
        with self.disk.installed():
            self.assertEqual(self.go_back(pc), expect)
        self.assertTrue(self.disk.full, "the disk never filled up: the fault wasn't reached")
        self.assert_end(pc, data)  # the code's own recovery, on a disk that is still full
        self.assertEqual(run("recover", "--state-dir", str(pc / "state")), {"ok": True, "action": "none"})  # the next try
        self.assert_end(pc, data)

    # ------------------------------------------------------------ stage

    def test_unpacking_the_backup_fills_the_disk_part_way_through_a_file(self):
        pc = self.pc()
        self.disk.arm(lambda p: ".hermes.chief-restore" in p and p.endswith("MEMORY.md"), room=100_000)
        self.full_disk_then_free(pc, "staging-failed", "newer")

    def test_the_staged_journal_fills_the_disk(self):
        pc = self.pc()
        self.disk.arm(lambda p: p.endswith(restore.JOURNAL + ".tmp"), room=40)
        self.full_disk_then_free(pc, "staging-failed", "newer")

    # ------------------------------------------------------------ apply: the safety backup

    def test_the_safety_backup_fills_the_disk_part_way(self):
        pc = self.pc()
        self.disk.arm(lambda p: p.endswith(".chiefbackup.partial"), room=4_000)
        self.full_disk_then_free(pc, "apply-failed", "newer")
        self.assertFalse((pc / "safety").exists() and any((pc / "safety").iterdir()))

    def test_the_safety_backups_database_snapshot_fills_the_disk(self):
        pc = self.pc()
        real = archive._copy_sqlite

        def full(src: Path, dst: Path) -> None:
            real(src, dst)
            with _real_open(dst, "r+b") as handle:
                handle.truncate(1024)  # what sqlite had written when the disk ran out
            raise sqlite3.OperationalError("database or disk is full")

        with mock.patch.object(archive, "_copy_sqlite", full):
            self.assertEqual(self.go_back(pc), "apply-failed")
        self.assert_end(pc, "newer")

    # ------------------------------------------------------------ apply: the journal, the swap, the carry, the remap

    def test_each_journal_write_of_the_apply_fills_the_disk(self):
        # 1: stage's; then apply's: "swapping", the step, after the swap, each carried folder, after the carry, "applied".
        self.assertGreaterEqual(self.journal_writes, 6)
        for nth in range(2, self.journal_writes + 1):
            with self.subTest(journal_write=nth):
                pc = self.pc()
                self.disk.arm(lambda p: p.endswith(restore.JOURNAL + ".tmp"), room=200, nth=nth)
                self.full_disk_then_free(pc, "apply-failed", "newer")
                safety = list((pc / "safety").glob("*.chiefbackup"))
                self.assertEqual(len(safety), 1)  # written before the swap began, and whole (assert_end)

    def test_the_copy_of_the_journal_a_rollback_needs_fills_the_disk(self):
        pc = self.pc()
        self.disk.arm(lambda p: p.endswith(restore.ROLLBACK_READY + ".tmp"), room=100)
        self.full_disk_then_free(pc, "apply-failed", "newer")

    def test_a_rename_of_the_swap_or_the_carry_fails_for_lack_of_space(self):
        for what, picks in (
            ("the live folder aside", lambda src, dst: os.path.basename(os.fspath(src)) == "hermes" and ".before-restore-" in os.fspath(dst)),
            ("the unpacked folder in", lambda src, dst: ".hermes.chief-restore" in os.fspath(src)),
            ("a carried folder", lambda src, dst: ".before-restore-" in os.fspath(src) and os.path.basename(os.fspath(src)) in ("bin", "node_modules")),
        ):
            with self.subTest(rename=what):
                pc = self.pc()
                done: list[str] = []

                def replace(src, dst, picks=picks, done=done):
                    if not done and picks(src, dst):
                        done.append(os.fspath(src))
                        raise _no_space()
                    return _real_replace(src, dst)

                with mock.patch.object(restore.os, "replace", replace):
                    self.assertEqual(self.go_back(pc), "apply-failed")
                self.assertTrue(done, "the rename never happened")
                self.assert_end(pc, "newer")

    def test_rewriting_a_config_file_after_the_swap_fills_the_disk(self):
        # A backup without secrets: the restore carries them over from the setup it replaces, so it rewrites .env.
        pc = self.pc(self.golden_plain)
        before = tree(pc / "hermes")
        self.disk.arm(lambda p: p.endswith(".env.chief-restore-tmp"), room=20)
        with self.disk.installed():
            self.assertEqual(self.go_back(pc), "apply-failed")
        self.assertTrue(self.disk.full)
        self.assert_end(pc, "newer", before)

    def test_apply_says_plainly_that_the_disk_is_full(self):
        pc = self.pc()
        (archive_file,) = (pc / "backups").glob("*.chiefbackup")
        state = str(pc / "state")
        run("stage", "--file", str(archive_file), "--parts", "setup", "--state-dir", state, "--hermes-root", str(pc / "hermes"), "--app-version", "0.1.58")
        self.disk.arm(lambda p: p.endswith(restore.JOURNAL + ".tmp"), room=10, nth=2)
        with self.disk.installed():
            answer = run("apply", "--state-dir", state, "--safety-dir", str(pc / "safety"), "--app-version", "0.1.58", "--keep-local")
        self.assertEqual(answer, {"ok": False, "error": restore._NO_SPACE})

    # ------------------------------------------------------------ after apply

    def test_windows_refuses_the_package_on_a_full_disk_and_the_rollback_still_runs(self):
        # The hand-off writes its job file and copies the helper; a full disk there fails it, and the app undoes the return.
        pc = self.pc()
        self.assertEqual(self.go_back(pc), "applied")
        self.disk.full = True
        with self.disk.installed():
            self.assertEqual(run("rollback", "--state-dir", str(pc / "state")), {"ok": True, "rolled_back": True})
        self.assert_end(pc, "newer")
        self.assertEqual(len(list((pc / "safety").glob("*.chiefbackup"))), 1)

    def test_a_rollback_cut_short_on_a_full_disk_is_finished_by_recover(self):
        pc = self.pc()
        self.assertEqual(self.go_back(pc), "applied")
        self.disk.full = True
        state = pc / "state"
        refused: list[str] = []

        def in_use(src, dst):
            if ".rolled-back-" in os.fspath(dst) and not refused:
                refused.append(os.fspath(dst))
                raise PermissionError(13, "in use")
            return _real_replace(src, dst)

        with self.disk.installed(), mock.patch.object(restore.os, "replace", in_use):
            self.assertFalse(run("rollback", "--state-dir", str(state))["ok"])
        self.assertEqual(json.loads((state / restore.JOURNAL).read_text(encoding="utf-8"))["state"], "rolling-back")
        with self.disk.installed():
            self.assertEqual(run("recover", "--state-dir", str(state)), {"ok": True, "action": "rolled-back"})
        self.assert_end(pc, "newer")

    def test_finishing_on_a_full_disk_keeps_the_data_from_before_the_update(self):
        pc = self.pc()
        self.assertEqual(self.go_back(pc), "applied")
        self.disk.full = True
        with self.disk.installed():
            self.assertEqual(run("finish", "--state-dir", str(pc / "state")), {"ok": True, "finished": True})
        self.assert_end(pc, "older")

    # ------------------------------------------------------------ `undo`: the next start of the version that began it

    def test_an_applied_return_is_undone_by_renames_and_the_next_recover_clears_what_it_left(self):
        pc = self.pc()
        self.assertEqual(self.go_back(pc), "applied")
        state, root = str(pc / "state"), str(pc / "hermes")
        args = ("undo", "--state-dir", state, "--hermes-root", root, "--app-version", "0.1.58")
        self.assertEqual(run(*args, "--check"), {"ok": True, "action": "undo", "state": "applied"})
        removed: list[str] = []
        with (
            mock.patch.object(restore.shutil, "rmtree", lambda p, **k: removed.append(str(p))),
            mock.patch.object(Path, "unlink", lambda p, **k: removed.append(str(p))),
        ):
            answer = run(*args)
        self.assertEqual(removed, [])  # nothing deleted at the start
        self.assertEqual(answer["action"], "undone")
        self.assertEqual(tree(pc / "hermes"), self.ref_new)
        (aside,) = answer["left"]
        self.assertTrue(Path(aside).is_dir() and ".rolled-back-" in aside)  # beside the data, under a clear name
        self.assertEqual([p.name.startswith(restore.UNDONE) for p in (pc / "state").iterdir()], [True])
        self.assertEqual(run(*args), {"ok": True, "action": "none"})  # done: the next start does nothing
        self.assertEqual(run("recover", "--state-dir", state), {"ok": True, "action": "none"})
        self.assertFalse(Path(aside).exists())
        self.assertEqual(list((pc / "state").iterdir()), [])
        self.assertEqual(tree(pc / "hermes"), self.ref_new)

    def test_a_journal_that_doesnt_fit_is_refused_and_nothing_moves(self):
        for change in (
            lambda j: j.pop("app_version"),
            lambda j: j.update(app_version="0.1.57"),
            lambda j: j.update(targets={"hermes": "elsewhere"}),
            lambda j: j["steps"][0].update(aside="elsewhere"),
            lambda j: j["steps"][0].update(had_old=False),
            lambda j: j.update(state="half-done"),
        ):
            pc = self.pc()
            self.assertEqual(self.go_back(pc), "applied")
            journal = pc / "state" / restore.JOURNAL
            data = json.loads(journal.read_text(encoding="utf-8"))
            change(data)
            journal.write_text(json.dumps(data), encoding="utf-8")
            before = tree(pc)
            answer = run("undo", "--state-dir", str(pc / "state"), "--hermes-root", str(pc / "hermes"), "--app-version", "0.1.58")
            self.assertEqual(answer, {"ok": False, "error": restore._DAMAGED, "code": "damaged"})
            self.assertEqual(tree(pc), before)
        pc = self.pc()
        self.assertEqual(self.go_back(pc), "applied")
        (pc / "state" / restore.JOURNAL).write_text('{"state": "app', encoding="utf-8")
        before = tree(pc)
        self.assertEqual(run("undo", "--state-dir", str(pc / "state"), "--hermes-root", str(pc / "hermes"), "--app-version", "0.1.58")["code"], "damaged")
        self.assertEqual(tree(pc), before)


if __name__ == "__main__":
    unittest.main()
