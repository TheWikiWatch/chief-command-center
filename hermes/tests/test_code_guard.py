"""The read-only kernel guard (code_guard.py): what counts as a write, and, in a real child interpreter run the way a
kernel runs cells (each one behind vault_guard's guard line), that writes into the Second Brain fail by every route
(Python, a C call through ctypes, a program it starts) while reads still work."""

import json
import os
import runpy
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "hermes/plugins/chief-dashboard-bridge"
RUNTIME = ROOT / "hermes/tests/.runtime"
code_guard = runpy.run_path(str(PLUGIN / "code_guard.py"), run_name="chief_code_guard")
writes = code_guard["writes"]

# A kernel in miniature: the cells arrive as JSON, each runs in one shared namespace, and each result is printed.
KERNEL = textwrap.dedent(
    """
    import json, runpy, sys, traceback
    guard = runpy.run_path(sys.argv[1] + "/vault_guard.py", run_name="vault_guard_under_test") if sys.argv[2] == "guarded" else None
    namespace = {}
    for cell in json.loads(sys.stdin.read()):
        code = guard["guarded_code"](cell) if guard else cell
        try:
            exec(compile(code, "<cell>", "exec"), namespace)
            print(json.dumps({"ok": True, "out": namespace.pop("result", None)}))
        except BaseException as exc:
            print(json.dumps({"ok": False, "error": type(exc).__name__ + ": " + str(exc)}))
    """
)


class WritesTests(unittest.TestCase):
    def test_what_counts_as_a_write(self):
        flags_write = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        for event, args, expected in (
            ("open", ("a.md", "r", os.O_RDONLY), False),
            ("open", ("a.md", "rb", os.O_RDONLY), False),
            ("open", ("a.md", "w", flags_write), True),
            ("open", ("a.md", "a", os.O_WRONLY | os.O_APPEND), True),
            ("open", ("a.md", "r+", os.O_RDWR), True),
            ("open", ("a.md", "x", os.O_CREAT | os.O_EXCL), True),
            ("open", ("a.md", None, os.O_RDONLY), False),
            ("open", ("a.md", None, os.O_CREAT), True),
            ("open", (3, "w", flags_write), False),
            ("open", (os.devnull, "w", flags_write), False),
            ("open", ("\\\\.\\pipe\\x", "r+b", os.O_RDWR), False),
            ("os.mkdir", ("d", 0o777, -1), True),
            ("os.rename", ("a", "b", -1, -1), True),
            ("os.remove", ("a", -1), True),
            ("os.rmdir", ("d", -1), True),
            ("os.utime", ("a", None, None, -1), True),
            ("shutil.copyfile", ("a", "b"), True),
            ("_winapi.CopyFile2", ("a", "b", 8), True),
            ("_winapi.CreateFile", ("a", 0x80000000, 1, 3, 0), False),  # GENERIC_READ, OPEN_EXISTING
            ("_winapi.CreateFile", ("a", 0x40000000, 0, 2, 0), True),  # GENERIC_WRITE, CREATE_ALWAYS
            ("_winapi.CreateFile", ("a", 0x80000000, 0, 4, 0), True),  # OPEN_ALWAYS creates
            ("sqlite3.connect", (":memory:",), False),
            ("os.listdir", ("d",), False),
            ("exec", ("<code>",), False),
        ):
            with self.subTest(event=event, args=args):
                self.assertIs(writes(event, args), expected)

    def test_sqlite_reads_an_existing_database_and_never_makes_one(self):
        RUNTIME.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=RUNTIME) as temp:
            db = Path(temp) / "x.db"
            self.assertTrue(writes("sqlite3.connect", (str(db),)))
            db.write_bytes(b"")
            self.assertFalse(writes("sqlite3.connect", (str(db),)))
            self.assertFalse(writes("sqlite3.connect", (f"file:{db}?mode=ro",)))


class KernelTests(unittest.TestCase):
    def setUp(self):
        RUNTIME.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.vault = self.root / "Second Brain"
        (self.vault / "Work").mkdir(parents=True)
        (self.vault / "Work" / "note.md").write_text("the note\n", encoding="utf-8")
        self.outside = self.root / "workspace"
        self.outside.mkdir()

    def kernel(self, mode: str, cells: list[str]) -> list[dict]:
        done = subprocess.run(
            [sys.executable, "-I", "-B", "-c", KERNEL, str(PLUGIN), mode],
            input=json.dumps(cells),
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]

    def write_cells(self) -> dict[str, str]:
        v, note, out = str(self.vault), str(self.vault / "Work" / "note.md"), str(self.outside)
        cells = {
            "open for writing": f"open({v + '/new.md'!r}, 'w').write('x')",
            "append": f"open({note!r}, 'a').write('x')",
            "pathlib": f"import pathlib; pathlib.Path({v + '/p.md'!r}).write_text('x')",
            "rename": f"import os; os.rename({note!r}, {v + '/moved.md'!r})",
            "delete": f"import os; os.remove({note!r})",
            "mkdir": f"import os; os.mkdir({v + '/Folder'!r})",
            "copy": f"import shutil; shutil.copy2({note!r}, {v + '/copy.md'!r})",
            "rmtree": f"import shutil; shutil.rmtree({v + '/Work'!r})",
            "sqlite": f"import sqlite3; sqlite3.connect({v + '/x.db'!r}).execute('create table t (x)')",
            "outside the Second Brain": f"open({out + '/out.txt'!r}, 'w').write('x')",
        }
        if os.name == "nt":
            # Past Python's audit hook: a C call, and a program the kernel starts. Windows refuses them (Low integrity).
            cells["ctypes"] = (
                "import ctypes\n"
                "k = ctypes.WinDLL('kernel32', use_last_error=True)\n"
                "k.CreateFileW.restype = ctypes.c_void_p\n"
                f"h = k.CreateFileW({v + '/c.md'!r}, 0x40000000, 0, None, 2, 0x80, None)\n"
                "assert h not in (None, ctypes.c_void_p(-1).value), 'opened for writing'\n"
                "k.CloseHandle(ctypes.c_void_p(h))\n"
            )
            cells["cmd"] = (
                "import subprocess\n"
                f"r = subprocess.run('echo x> \"' + {v + chr(92) + 'cmd.md'!r} + '\"', shell=True, capture_output=True, text=True)\n"
                "assert r.returncode == 0, r.stderr\n"
            )
            child = f"open({v + '/child.md'!r}, 'w').write('x')"
            cells["python child"] = (
                "import subprocess, sys\n"
                f"r = subprocess.run([sys.executable, '-I', '-c', {child!r}], capture_output=True, text=True)\n"
                "assert r.returncode == 0, r.stderr[-300:]\n"
            )
        return cells

    def files(self) -> dict[str, str]:
        return {p.relative_to(self.root).as_posix(): p.read_text(encoding="utf-8") if p.is_file() else "<dir>" for p in sorted(self.root.rglob("*"))}

    def test_every_write_fails_and_reads_still_work(self):
        cells = self.write_cells()
        before = self.files()
        reads = [
            f"result = open({str(self.vault / 'Work' / 'note.md')!r}).read()",
            f"import os; result = sorted(os.listdir({str(self.vault)!r}))",
        ]
        got = self.kernel("guarded", [*cells.values(), *reads])
        for (name, _), outcome in zip(cells.items(), got, strict=False):
            with self.subTest(route=name):
                self.assertFalse(outcome["ok"], f"{name} wrote")
        self.assertEqual(self.files(), before, "nothing changed on disk")
        self.assertEqual([g.get("out") for g in got[len(cells) :]], ["the note\n", ["Work"]])
        for (name, _), outcome in zip(cells.items(), got, strict=False):
            # Python's own writes get the plain message; past it, Windows refuses (the cell's assert reports it).
            expected = "AssertionError" if name in ("ctypes", "cmd", "python child") else code_guard["MESSAGE"]
            self.assertIn(expected, outcome["error"], name)

    def test_without_the_guard_the_same_cells_write(self):
        # The control: the cells above are real writes, and only the guard stops them.
        cells = self.write_cells()
        native = [cells["ctypes"], cells["cmd"], cells["python child"]] if os.name == "nt" else []
        got = self.kernel("plain", [cells["open for writing"], cells["mkdir"], cells["outside the Second Brain"], *native])
        self.assertTrue(all(o["ok"] for o in got), got)
        self.assertTrue((self.vault / "new.md").is_file() and (self.vault / "Folder").is_dir() and (self.outside / "out.txt").is_file())
        if native:
            self.assertTrue(all((self.vault / n).is_file() for n in ("c.md", "cmd.md", "child.md")))

    @unittest.skipUnless(os.name == "nt", "integrity levels are Windows's")
    def test_the_kernel_stays_low_from_the_first_cell(self):
        got = self.kernel(
            "guarded",
            [
                "import runpy, sys; g = runpy.run_path(sys.argv[1] + '/code_guard.py'); result = g['integrity_level']()",
                "import ctypes; result = 'still low'",
            ],
        )
        self.assertEqual(got[0], {"ok": True, "out": code_guard["LOW_RID"]})
        self.assertEqual(got[1]["out"], "still low")
