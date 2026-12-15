"""Unit tests for the compat breakaway job harness and first-card end-to-end contract harness."""

from __future__ import annotations

import ast
import contextlib
import ctypes
import faulthandler
import importlib.util
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "hermes" / "tests" / ".runtime"


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


compat = _load("compat_under_test", "packaging/upstream/compat.py")
harness = _load("first_card_harness_under_test", "hermes/tests/contract/first_card_harness.py")


def _make_kanban_db(path: Path, card_id: str = "t_first", assignee: str = "resea-desk", status: str = "ready") -> None:
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE tasks (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                assignee TEXT,
                completed_at REAL,
                current_run_id INTEGER,
                last_failure_error TEXT
            );
            CREATE TABLE task_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                status TEXT,
                outcome TEXT,
                summary TEXT,
                error TEXT,
                ended_at REAL
            );
            CREATE TABLE task_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                kind TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO tasks (id, status, assignee, completed_at, current_run_id, last_failure_error) VALUES (?, ?, ?, NULL, NULL, NULL)",
            (card_id, status, assignee),
        )
        conn.commit()
    finally:
        conn.close()


def _mark_card_done(path: Path, card_id: str, summary: str = harness.HANDOFF_SUMMARY) -> None:
    conn = sqlite3.connect(path)
    try:
        cur = conn.execute(
            "INSERT INTO task_runs (task_id, status, outcome, summary, error, ended_at) VALUES (?, 'completed', 'completed', ?, NULL, 1000.0)",
            (card_id, summary),
        )
        run_id = cur.lastrowid
        conn.execute("UPDATE tasks SET status = 'done', completed_at = 1000.0, current_run_id = ? WHERE id = ?", (run_id, card_id))
        conn.execute("INSERT INTO task_events (task_id, kind) VALUES (?, 'claimed')", (card_id,))
        conn.execute("INSERT INTO task_events (task_id, kind) VALUES (?, 'completed')", (card_id,))
        conn.commit()
    finally:
        conn.close()


class _BoundedTestCase(unittest.TestCase):
    """Arms a 120s faulthandler watchdog around every test so no hang can stall CI."""

    def setUp(self) -> None:
        super().setUp()
        faulthandler.dump_traceback_later(120, exit=True)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)


class CompatBreakawayHarnessTests(_BoundedTestCase):
    def test_windows_breakaway_probe_handles_refusal_and_success(self):
        if os.name != "nt":
            self.assertEqual(compat.windows_breakaway_available(), (True, "posix"))
            return
        ok, detail = compat.windows_breakaway_available(sys.executable)
        self.assertIsInstance(ok, bool)
        self.assertTrue(detail)

        denied = PermissionError(13, "Access is denied")
        denied.winerror = 5
        with mock.patch.object(compat.subprocess, "run", side_effect=denied):
            self.assertEqual(compat.windows_breakaway_available(sys.executable), (False, "WinError 5: Access is denied"))

        with mock.patch.object(compat.subprocess, "run", return_value=types.SimpleNamespace(returncode=0)):
            self.assertEqual(compat.windows_breakaway_available(sys.executable), (True, "ok"))

    @unittest.skipUnless(os.name == "nt", "Windows Job Objects are Windows-only")
    def test_create_breakaway_job_sets_kill_on_close_and_breakaway_ok(self):
        from ctypes import wintypes

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", ctypes.c_ulonglong * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.QueryInformationJobObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryInformationJobObject.restype = wintypes.BOOL

        job = compat.create_breakaway_job()
        try:
            info = _ExtendedLimit()
            returned = wintypes.DWORD()
            ok = kernel32.QueryInformationJobObject(
                job,
                compat.JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                ctypes.byref(info),
                ctypes.sizeof(info),
                ctypes.byref(returned),
            )
            self.assertTrue(ok, f"QueryInformationJobObject failed: {ctypes.get_last_error()}")
            flags = info.BasicLimitInformation.LimitFlags
            expected = compat.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | compat.JOB_OBJECT_LIMIT_BREAKAWAY_OK
            self.assertEqual(flags & expected, expected)
        finally:
            compat._close_win_handle(job)

    def test_run_propagates_breakaway_availability_and_falls_back_cleanly(self):
        cmd = [sys.executable, "-B", "-c", f"import os; print(os.environ.get({compat.BREAKAWAY_ENV!r}, ''))"]
        with mock.patch.object(compat, "windows_breakaway_available", return_value=(False, "WinError 5: Access is denied")):
            ok, out = compat.run(cmd, dict(os.environ), timeout=30, allow_breakaway_job=True)
        self.assertTrue(ok, out)
        self.assertEqual(out.strip(), "0")

        # If breakaway probe passes but job assignment raises OSError, compat.run degrades cleanly to plain subprocess.
        with (
            mock.patch.object(compat, "windows_breakaway_available", return_value=(True, "ok")),
            mock.patch.object(compat, "_run_in_breakaway_job", side_effect=PermissionError("refused")),
        ):
            ok, out = compat.run(cmd, dict(os.environ), timeout=30, allow_breakaway_job=True)
        self.assertTrue(ok, out)
        expected = "0" if os.name == "nt" else "1"
        self.assertEqual(out.strip(), expected)

    def test_compat_keeps_seventeen_checks_and_enables_breakaway_job_for_mint_e2e(self):
        source = (ROOT / "packaging" / "upstream" / "compat.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        check_calls = []
        result_appends = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "check":
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    check_calls.append(node.args[0].value)
                elif node.args:
                    check_calls.append("<dynamic>")
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "append"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "results"
            ):
                result_appends += 1
        # 16 `check(...)` calls + 1 direct `results.append(("private Hermes names used (review)", ...))` = 17.
        # (The other `results.append` is inside `def check` itself.)
        self.assertEqual(len(check_calls), 16, check_calls)
        self.assertEqual(result_appends, 2)
        self.assertIn('contract("run_mint_e2e_contract.py", breakaway_job=True)', source)


class LoopbackCardModelTests(_BoundedTestCase):
    def _post_json(self, url: str, body: dict) -> tuple[str, bytes]:
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.headers.get("Content-Type", ""), res.read()

    def test_models_worker_turns_streaming_deferred_and_goal_judge(self):
        with harness.LoopbackCardModel() as model:
            with urllib.request.urlopen(f"{model.base_url}/models", timeout=5) as res:
                models = json.loads(res.read())
            self.assertEqual(models["data"][0]["id"], harness.MODEL_ID)

            # 1) Eager kanban_complete (non-streaming)
            ctype, raw = self._post_json(
                f"{model.base_url}/chat/completions",
                {
                    "model": harness.MODEL_ID,
                    "messages": [{"role": "user", "content": "# Kanban task t1: First job\nwork kanban task t1"}],
                    "tools": [{"type": "function", "function": {"name": "kanban_complete"}}],
                    "stream": False,
                },
            )
            self.assertIn("application/json", ctype)
            data = json.loads(raw)
            tc = data["choices"][0]["message"]["tool_calls"][0]
            self.assertEqual(tc["function"]["name"], "kanban_complete")
            self.assertEqual(json.loads(tc["function"]["arguments"])["summary"], harness.HANDOFF_SUMMARY)

            # 2) Deferred kanban_complete wrapped in tool_call (streaming SSE)
            ctype, raw = self._post_json(
                f"{model.base_url}/chat/completions",
                {
                    "model": harness.MODEL_ID,
                    "messages": [{"role": "user", "content": "work kanban task t1"}],
                    "tools": [{"type": "function", "function": {"name": "tool_call"}}],
                    "stream": True,
                },
            )
            self.assertIn("text/event-stream", ctype)
            text = raw.decode("utf-8")
            self.assertIn("data: [DONE]", text)
            self.assertIn('"name": "tool_call"', text)
            self.assertIn("kanban_complete", text)

            # 3) Post-tool final assistant reply
            _ctype, raw = self._post_json(
                f"{model.base_url}/chat/completions",
                {
                    "model": harness.MODEL_ID,
                    "messages": [
                        {"role": "user", "content": "work kanban task t1"},
                        {"role": "assistant", "content": None, "tool_calls": [tc]},
                        {"role": "tool", "tool_call_id": tc["id"], "content": '{"ok": true, "status": "done"}'},
                    ],
                    "stream": False,
                },
            )
            final = json.loads(raw)["choices"][0]
            self.assertEqual(final["finish_reason"], "stop")
            self.assertEqual(final["message"]["content"], harness.HANDOFF_SUMMARY)

            # 4) Goal-mode judge prompt returns JSON {"verdict": "done", ...}
            _ctype, raw = self._post_json(
                f"{model.base_url}/chat/completions",
                {
                    "model": harness.MODEL_ID,
                    "messages": [
                        {"role": "system", "content": "You are a strict judge evaluating whether an autonomous agent has achieved a user's stated goal."},
                        {"role": "user", "content": "Goal:\nFirst job\n\nAgent's most recent response:\nDone\n\nIs the goal satisfied?"},
                    ],
                    "stream": False,
                },
            )
            verdict = json.loads(json.loads(raw)["choices"][0]["message"]["content"])
            self.assertEqual(verdict["verdict"], "done")
            # 5) Auxiliary non-tool call (e.g. auto-title) gets plain text without counting as a worker turn
            _ctype, raw = self._post_json(
                f"{model.base_url}/chat/completions",
                {
                    "model": harness.MODEL_ID,
                    "messages": [{"role": "user", "content": "Generate a 3-word title for this session."}],
                    "stream": False,
                },
            )
            aux = json.loads(raw)["choices"][0]
            self.assertEqual(aux["finish_reason"], "stop")
            self.assertIsInstance(aux["message"]["content"], str)
            self.assertEqual(model.worker_calls, 3)
            self.assertEqual(model.complete_tool_calls, 2)
            self.assertEqual(model.judge_calls, 1)

    def test_loopback_model_stop_is_bounded_with_idle_and_stalled_clients(self):
        # Immediate start -> stop with zero requests must not race or deadlock in shutdown().
        t0 = time.monotonic()
        with harness.LoopbackCardModel():
            pass
        self.assertLess(time.monotonic() - t0, 3.0)

        # A stalled half-open client socket must never hang LoopbackCardModel.stop() / server_close().
        model = harness.LoopbackCardModel().start()
        sock = socket.create_connection(("127.0.0.1", model.port), timeout=5.0)
        self.addCleanup(sock.close)
        sock.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 9999\r\n\r\n{")
        t1 = time.monotonic()
        model.stop()
        elapsed = time.monotonic() - t1
        self.assertLess(elapsed, 3.0, f"LoopbackCardModel.stop() stalled for {elapsed:.2f}s with a half-open client")


class FirstCardHarnessLogicTests(_BoundedTestCase):
    def setUp(self):
        super().setUp()
        RUNTIME.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.helper_home = self.root / "profiles" / "resea-desk"
        self.chief_home = self.root / "profiles" / "chief"
        self.helper_home.mkdir(parents=True)
        self.chief_home.mkdir(parents=True)
        self.lock_dir = self.root / "locks"
        self.log_path = self.root / "gw.log"
        self.db_path = self.root / "kanban.db"
        _make_kanban_db(self.db_path)

    def test_config_context_managers_rewrite_and_restore_even_on_error(self):
        helper_cfg = self.helper_home / "config.yaml"
        original_helper = "providers:\n  local-model:\n    base_url: http://127.0.0.1:9/v1\nmodel:\n  provider: local-model\n"
        helper_cfg.write_text(original_helper, encoding="utf-8", newline="\n")

        with self.assertRaises(RuntimeError):
            with harness.with_helper_model_url(helper_cfg, "http://127.0.0.1:9/v1", "http://127.0.0.1:19999/v1"):
                self.assertIn("http://127.0.0.1:19999/v1", helper_cfg.read_text(encoding="utf-8"))
                raise RuntimeError("boom")
        self.assertEqual(helper_cfg.read_text(encoding="utf-8"), original_helper)

        chief_cfg = self.chief_home / "config.yaml"
        original_chief = "model:\n  provider: local-model\n"
        chief_cfg.write_text(original_chief, encoding="utf-8", newline="\n")
        with harness.with_dispatch_profiles(chief_cfg, ["resea-desk"]):
            self.assertIn("dispatch_profiles", chief_cfg.read_text(encoding="utf-8"))
            self.assertIn("resea-desk", chief_cfg.read_text(encoding="utf-8"))
        self.assertEqual(chief_cfg.read_text(encoding="utf-8"), original_chief)

        with self.assertRaises(RuntimeError):
            with (
                harness.with_helper_model_url(helper_cfg, "http://127.0.0.1:9/v1", "http://127.0.0.1:19999/v1"),
                harness.with_helper_gateway_isolation(helper_cfg),
            ):
                text = helper_cfg.read_text(encoding="utf-8")
                self.assertIn("http://127.0.0.1:19999/v1", text)
                self.assertIn("standalone: true", text)
                self.assertIn("dispatch_in_gateway: false", text)
                raise RuntimeError("boom")
        self.assertEqual(helper_cfg.read_text(encoding="utf-8"), original_helper)

    def test_helper_gateway_command_env_and_early_exit(self):
        class _DeadProc:
            pid = 99999
            returncode = 78

            def poll(self):
                return 78

            def wait(self, timeout=None):
                return 78

        gw = harness.HelperGateway(
            python_exe=sys.executable,
            helper_home=self.helper_home,
            hermes_root=self.root,
            lock_dir=self.lock_dir,
            log_path=self.log_path,
            env={"PATH": os.environ.get("PATH", "")},
            listen_port=18123,
            popen_fn=lambda *a, **kw: _DeadProc(),
        )
        cmd = gw.command()
        self.assertIn("--force", cmd)
        self.assertIn("--sessions-only", cmd)
        self.assertIn("127.0.0.1:18123", cmd)
        gw_env = gw.gateway_env()
        self.assertEqual(gw_env["HERMES_HOME"], str(self.helper_home))
        self.assertEqual(gw_env["HERMES_KANBAN_DISPATCH_IN_GATEWAY"], "0")
        with gw:
            ok, reason = gw.wait_ready(timeout=2.0, poll_interval=0.05)
        self.assertFalse(ok)
        self.assertIn("exited early (78)", reason)

    def test_run_first_card_e2e_primary_gateway_path(self):
        class _FakeGateway(harness.HelperGateway):
            def start(self):
                return self

            def wait_ready(self, timeout=90.0, poll_interval=0.5):
                return True, "ready"

            def stop(self):
                pass

        model = harness.LoopbackCardModel()

        def _fake_dispatch(db_path: Path):
            model.worker_calls += 1
            model.complete_tool_calls += 1
            _mark_card_done(db_path, "t_first")
            return types.SimpleNamespace(spawned=[("t_first", "resea-desk", str(self.helper_home))], auto_blocked=[])

        outcome = harness.run_first_card_e2e(
            card_id="t_first",
            helper_id="resea-desk",
            helper_home=self.helper_home,
            hermes_root=self.root,
            lock_dir=self.lock_dir,
            log_path=self.log_path,
            model=model,
            env={},
            gateway_cls=_FakeGateway,
            dispatch_fn=_fake_dispatch,
            card_timeout=5.0,
        )
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["mode"], "gateway")
        self.assertEqual(outcome["mode_label"], "breakaway")
        self.assertEqual(outcome["status"], "done")
        self.assertTrue(outcome["spawned"])

    def test_run_first_card_e2e_uses_in_process_fallback_on_breakaway_error(self):
        class _FakeGateway(harness.HelperGateway):
            def start(self):
                return self

            def wait_ready(self, timeout=90.0, poll_interval=0.5):
                return True, "ready"

            def stop(self):
                pass

        model = harness.LoopbackCardModel()

        def _failing_dispatch(db_path: Path):
            conn = sqlite3.connect(db_path)
            try:
                conn.execute("UPDATE tasks SET status = 'blocked' WHERE id = 't_first'")
                conn.commit()
            finally:
                conn.close()
            return types.SimpleNamespace(spawned=[("t_first", "resea-desk", str(self.helper_home))], auto_blocked=[])

        fallback_reasons: list[str] = []

        def _fallback(reason: str) -> tuple[bool, str]:
            fallback_reasons.append(reason)
            model.worker_calls += 1
            model.complete_tool_calls += 1
            _mark_card_done(self.db_path, "t_first")
            return True, "completed in-process"

        with mock.patch.object(harness, "_read_worker_log_tail", return_value="Gateway inaccessible: windows_breakaway_unavailable (WinError 5)"):
            outcome = harness.run_first_card_e2e(
                card_id="t_first",
                helper_id="resea-desk",
                helper_home=self.helper_home,
                hermes_root=self.root,
                lock_dir=self.lock_dir,
                log_path=self.log_path,
                model=model,
                env={},
                gateway_cls=_FakeGateway,
                dispatch_fn=_failing_dispatch,
                fallback_runner=_fallback,
                card_timeout=5.0,
            )
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["mode"], "in_process_fallback")
        self.assertEqual(outcome["mode_label"], "fallback")
        self.assertEqual(outcome["status"], "done")
        self.assertEqual(len(fallback_reasons), 1)
        self.assertIn(harness.BREAKAWAY_MARKER, fallback_reasons[0])

    def test_run_first_card_e2e_fails_when_card_completes_without_model_call(self):
        class _FakeGateway(harness.HelperGateway):
            def start(self):
                return self

            def wait_ready(self, timeout=90.0, poll_interval=0.5):
                return True, "ready"

            def stop(self):
                pass

        model = harness.LoopbackCardModel()

        def _cheat_dispatch(db_path: Path):
            # Mutates SQLite directly without calling the test model — must FAIL!
            _mark_card_done(db_path, "t_first")
            return types.SimpleNamespace(spawned=[("t_first", "resea-desk", str(self.helper_home))], auto_blocked=[])

        outcome = harness.run_first_card_e2e(
            card_id="t_first",
            helper_id="resea-desk",
            helper_home=self.helper_home,
            hermes_root=self.root,
            lock_dir=self.lock_dir,
            log_path=self.log_path,
            model=model,
            env={},
            gateway_cls=_FakeGateway,
            dispatch_fn=_cheat_dispatch,
            card_timeout=5.0,
        )
        self.assertFalse(outcome["ok"], "direct SQLite completion without model call must not pass")

    def _make_full_team_db(self) -> dict[str, str]:
        """Create a full-column kanban.db with all 5 helpers matching state entering phase_first_card."""
        cards = {
            "researcher": "t_resea",
            "writer": "t_write",
            "builder": "t_build",
            "operator": "t_opera",
            "reviewer": "t_revie",
        }
        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript(
                """
                DROP TABLE IF EXISTS kanban_notify_subs;
                DROP TABLE IF EXISTS task_events;
                DROP TABLE IF EXISTS task_runs;
                DROP TABLE IF EXISTS tasks;
                CREATE TABLE tasks (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    assignee TEXT,
                    claim_lock TEXT,
                    worker_pid INTEGER,
                    completed_at REAL,
                    current_run_id INTEGER,
                    last_failure_error TEXT,
                    goal_max_turns INTEGER
                );
                CREATE TABLE task_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    status TEXT,
                    outcome TEXT,
                    summary TEXT,
                    error TEXT,
                    worker_pid INTEGER,
                    ended_at REAL
                );
                CREATE TABLE task_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    kind TEXT NOT NULL
                );
                CREATE TABLE kanban_notify_subs (
                    task_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    chat_id TEXT NOT NULL,
                    thread_id TEXT NOT NULL DEFAULT '',
                    chat_type TEXT,
                    notifier_profile TEXT,
                    delivery_mode TEXT NOT NULL DEFAULT 'notify',
                    PRIMARY KEY (task_id, platform, chat_id, thread_id)
                );
                """
            )
            for role, cid in cards.items():
                status = "blocked" if role == "reviewer" else "ready"
                conn.execute(
                    "INSERT INTO tasks (id, status, assignee, claim_lock, worker_pid, completed_at, current_run_id, last_failure_error, goal_max_turns) "
                    "VALUES (?, ?, ?, NULL, NULL, NULL, NULL, NULL, 8)",
                    (cid, status, f"{role[:5]}-desk"),
                )
                conn.execute(
                    "INSERT INTO kanban_notify_subs (task_id, platform, chat_id, thread_id, chat_type, notifier_profile, delivery_mode) "
                    "VALUES (?, 'command_center', 'owner', '', 'dm', 'chief', 'notify+wake')",
                    (cid,),
                )
            # Mirror phase_helper("reviewer"): one closed blocked run, now unclaimed.
            conn.execute(
                "INSERT INTO task_runs (task_id, status, outcome, summary, error, worker_pid, ended_at) "
                "VALUES (?, 'blocked', 'blocked', NULL, 'Needs the brief narrowed.', NULL, 900.0)",
                (cards["reviewer"],),
            )
            conn.commit()
        finally:
            conn.close()
        return cards

    def _spawn_sleeper(self, seconds: float) -> subprocess.Popen:
        kwargs: dict = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen([sys.executable, "-B", "-c", f"import time; time.sleep({seconds!r})"], **kwargs)
        self.addCleanup(harness.stop_pid, proc.pid, proc=proc, timeout=5.0)
        return proc

    def test_worker_exits_before_gateway_stop_and_sibling_cards_stay_untouched(self):
        """Reproduces compat-c9d122b: worker stays alive briefly after kanban_complete; gateway must not stop first."""
        cards = self._make_full_team_db()
        events: list[str] = []
        worker_holder: dict[str, subprocess.Popen] = {}
        worker_alive_at_gw_stop: list[bool] = []

        class _TrackingGateway(harness.HelperGateway):
            def start(self):
                return self

            def wait_ready(self, timeout=90.0, poll_interval=0.5):
                return True, "ready"

            def stop(self):
                proc = worker_holder.get("proc")
                worker_alive_at_gw_stop.append(bool(proc is not None and (proc.poll() is None or harness.pid_alive(proc.pid))))
                events.append("gateway_stopped")

        model = harness.LoopbackCardModel()

        def _dispatch_with_trailing_worker(db_path: Path):
            # Simulates kanban_worker_client staying alive ~0.6s after kanban_complete while awaiting prompt.receipt.
            worker = self._spawn_sleeper(0.6)
            worker_holder["proc"] = worker
            model.worker_calls += 1
            model.complete_tool_calls += 1
            conn = sqlite3.connect(db_path)
            try:
                cur = conn.execute(
                    "INSERT INTO task_runs (task_id, status, outcome, summary, error, worker_pid, ended_at) "
                    "VALUES (?, 'completed', 'completed', ?, NULL, ?, 1000.0)",
                    (cards["researcher"], harness.HANDOFF_SUMMARY, worker.pid),
                )
                run_id = cur.lastrowid
                conn.execute(
                    "UPDATE tasks SET status = 'done', completed_at = 1000.0, current_run_id = ?, worker_pid = NULL WHERE id = ?",
                    (run_id, cards["researcher"]),
                )
                conn.execute("INSERT INTO task_events (task_id, kind) VALUES (?, 'completed')", (cards["researcher"],))
                conn.commit()
            finally:
                conn.close()
            return types.SimpleNamespace(
                spawned=[(cards["researcher"], "resea-desk", str(self.helper_home))],
                auto_blocked=[],
                worker_pids=[worker.pid],
                worker_procs={worker.pid: worker},
            )

        outcome = harness.run_first_card_e2e(
            card_id=cards["researcher"],
            helper_id="resea-desk",
            helper_home=self.helper_home,
            hermes_root=self.root,
            lock_dir=self.lock_dir,
            log_path=self.log_path,
            model=model,
            env={},
            gateway_cls=_TrackingGateway,
            dispatch_fn=_dispatch_with_trailing_worker,
            card_timeout=5.0,
            worker_exit_timeout=5.0,
        )
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(events, ["gateway_stopped"])
        self.assertEqual(worker_alive_at_gw_stop, [False], "HelperGateway stopped while kanban_worker_client was still alive")
        self.assertEqual(outcome["surviving_pids"], [])
        self.assertFalse(harness.pid_alive(worker_holder["proc"].pid))

        for role in ("writer", "builder", "operator"):
            snap = harness.read_card_snapshot(self.db_path, cards[role])
            self.assertEqual(snap["status"], "ready", snap)
            self.assertIsNone(snap["claim_lock"], snap)
            self.assertIsNone(snap["worker_pid"], snap)
            self.assertEqual(snap["run_count"], 0, snap)
            self.assertEqual(snap["active_run_count"], 0, snap)
            self.assertEqual(snap["live_worker_pids"], [], snap)
        rev = harness.read_card_snapshot(self.db_path, cards["reviewer"])
        self.assertEqual(rev["status"], "blocked", rev)
        self.assertIsNone(rev["claim_lock"], rev)
        self.assertEqual(rev["run_count"], 1, rev)
        self.assertEqual(rev["active_run_count"], 0, rev)
        self.assertEqual(rev["live_worker_pids"], [], rev)

    def test_hung_worker_is_force_stopped_by_pid_before_gateway_stop(self):
        cards = self._make_full_team_db()
        worker = self._spawn_sleeper(60.0)
        worker_alive_at_gw_stop: list[bool] = []

        class _TrackingGateway(harness.HelperGateway):
            def start(self):
                return self

            def wait_ready(self, timeout=90.0, poll_interval=0.5):
                return True, "ready"

            def stop(self):
                worker_alive_at_gw_stop.append(worker.poll() is None or harness.pid_alive(worker.pid))

        model = harness.LoopbackCardModel()

        def _dispatch_hung_worker(db_path: Path):
            model.worker_calls += 1
            model.complete_tool_calls += 1
            _mark_card_done(db_path, cards["researcher"])
            return types.SimpleNamespace(
                spawned=[(cards["researcher"], "resea-desk", str(self.helper_home))],
                auto_blocked=[],
                worker_pids=[worker.pid],
                worker_procs={worker.pid: worker},
            )

        outcome = harness.run_first_card_e2e(
            card_id=cards["researcher"],
            helper_id="resea-desk",
            helper_home=self.helper_home,
            hermes_root=self.root,
            lock_dir=self.lock_dir,
            log_path=self.log_path,
            model=model,
            env={},
            gateway_cls=_TrackingGateway,
            dispatch_fn=_dispatch_hung_worker,
            card_timeout=5.0,
            worker_exit_timeout=0.3,
        )
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(worker_alive_at_gw_stop, [False], "hung worker must be stopped before HelperGateway stops")
        self.assertEqual(outcome["surviving_pids"], [])
        self.assertFalse(harness.pid_alive(worker.pid))

    def test_finally_cleanup_stops_worker_and_rogue_root_gateway_on_exception(self):
        cards = self._make_full_team_db()
        worker = self._spawn_sleeper(60.0)
        rogue_gw = self._spawn_sleeper(60.0)
        # Simulate a rogue root multiplexer gateway recording its PID in the sandbox root.
        (self.root / "gateway.pid").write_text(json.dumps({"pid": rogue_gw.pid}), encoding="utf-8")

        class _FakeGateway(harness.HelperGateway):
            def start(self):
                return self

            def wait_ready(self, timeout=90.0, poll_interval=0.5):
                return True, "ready"

            def stop(self):
                pass

        def _exploding_dispatch(db_path: Path):
            conn = sqlite3.connect(db_path)
            try:
                conn.execute("UPDATE tasks SET worker_pid = ? WHERE id = ?", (worker.pid, cards["researcher"]))
                conn.commit()
            finally:
                conn.close()
            raise RuntimeError("simulated dispatch failure")

        with self.assertRaisesRegex(RuntimeError, "simulated dispatch failure"):
            harness.run_first_card_e2e(
                card_id=cards["researcher"],
                helper_id="resea-desk",
                helper_home=self.helper_home,
                hermes_root=self.root,
                lock_dir=self.lock_dir,
                log_path=self.log_path,
                model=harness.LoopbackCardModel(),
                env={},
                gateway_cls=_FakeGateway,
                dispatch_fn=_exploding_dispatch,
                card_timeout=2.0,
                worker_exit_timeout=0.2,
            )
        self.assertFalse(harness.pid_alive(worker.pid), "spawned worker PID survived exception")
        self.assertFalse(harness.pid_alive(rogue_gw.pid), "rogue sandbox root gateway PID survived exception")

    def test_read_card_snapshot_detects_rogue_builder_dispatch(self):
        """Verifies read_card_snapshot flags the exact compat-c9d122b failure state (builder running with live PID)."""
        cards = self._make_full_team_db()
        rogue_builder = self._spawn_sleeper(30.0)
        conn = sqlite3.connect(self.db_path)
        try:
            cur = conn.execute(
                "INSERT INTO task_runs (task_id, status, outcome, summary, error, worker_pid, ended_at) VALUES (?, 'running', NULL, NULL, NULL, ?, NULL)",
                (cards["builder"], rogue_builder.pid),
            )
            conn.execute(
                "UPDATE tasks SET status = 'running', claim_lock = 'host:1', worker_pid = ?, current_run_id = ? WHERE id = ?",
                (rogue_builder.pid, cur.lastrowid, cards["builder"]),
            )
            conn.commit()
        finally:
            conn.close()

        snap = harness.read_card_snapshot(self.db_path, cards["builder"])
        self.assertEqual(snap["status"], "running")
        self.assertEqual(snap["claim_lock"], "host:1")
        self.assertEqual(snap["run_count"], 1)
        self.assertEqual(snap["active_run_count"], 1)
        self.assertEqual(snap["live_worker_pids"], [rogue_builder.pid])

    def _assert_other_four_cards_untouched(self, db_path: Path, cards: dict[str, str]) -> None:
        for role in ("writer", "builder", "operator"):
            snap = harness.read_card_snapshot(db_path, cards[role])
            self.assertEqual(snap["status"], "ready", snap)
            self.assertIsNone(snap["claim_lock"], snap)
            self.assertIsNone(snap["worker_pid"], snap)
            self.assertIsNone(snap["current_run_id"], snap)
            self.assertIsNone(snap["completed_at"], snap)
            self.assertEqual(snap["run_count"], 0, snap)
            self.assertEqual(snap["active_run_count"], 0, snap)
            self.assertEqual(snap["live_worker_pids"], [], snap)
        rev = harness.read_card_snapshot(db_path, cards["reviewer"])
        self.assertEqual(rev["status"], "blocked", rev)
        self.assertIsNone(rev["claim_lock"], rev)
        self.assertIsNone(rev["worker_pid"], rev)
        self.assertEqual(rev["run_count"], 1, rev)
        self.assertEqual(rev["active_run_count"], 0, rev)
        self.assertEqual(rev["live_worker_pids"], [], rev)

    def _safe_child_env(self) -> dict[str, str]:
        return {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP"}}

    def _make_real_process_gateway_cls(self, gw_holder: dict[str, subprocess.Popen]) -> type[harness.HelperGateway]:
        test_case = self

        class _RealProcessGateway(harness.HelperGateway):
            def __init__(self, **kwargs):
                def _spawn_gateway(_cmd, **popen_kwargs):
                    test_case.assertEqual(popen_kwargs.get("stdin"), subprocess.DEVNULL)
                    test_case.assertIs(popen_kwargs.get("close_fds"), True)
                    proc = subprocess.Popen(
                        [sys.executable, "-B", "-c", "import time; time.sleep(60.0)"],
                        **popen_kwargs,
                    )
                    test_case.addCleanup(harness.stop_pid, proc.pid, proc=proc, timeout=5.0)
                    gw_holder["proc"] = proc
                    (kwargs["helper_home"] / "gateway.pid").write_text(json.dumps({"pid": proc.pid}), encoding="utf-8")
                    return proc

                kwargs["popen_fn"] = _spawn_gateway
                kwargs["discover_fn"] = lambda _home: types.SimpleNamespace(state="ready")
                super().__init__(**kwargs)

        return _RealProcessGateway

    def test_breakaway_path_completes_only_researcher_stops_all_pids_and_reports_breakaway_mode(self):
        cards = self._make_full_team_db()
        gw_holder: dict[str, subprocess.Popen] = {}
        worker_holder: dict[str, subprocess.Popen] = {}
        worker_script = (
            "import json, os, sqlite3, sys, time, urllib.request\n"
            "db_path, card_id, model_url, summary = sys.argv[1:5]\n"
            "req = urllib.request.Request(\n"
            "    model_url + '/chat/completions',\n"
            "    data=json.dumps({\n"
            "        'model': 'tiny-local',\n"
            "        'messages': [{'role': 'user', 'content': 'work kanban task ' + card_id}],\n"
            "        'tools': [{'type': 'function', 'function': {'name': 'kanban_complete'}}],\n"
            "        'stream': False,\n"
            "    }).encode('utf-8'),\n"
            "    headers={'Content-Type': 'application/json'},\n"
            "    method='POST',\n"
            ")\n"
            "with urllib.request.urlopen(req, timeout=5) as res:\n"
            "    res.read()\n"
            "conn = sqlite3.connect(db_path)\n"
            "try:\n"
            "    cur = conn.execute(\n"
            '        "INSERT INTO task_runs (task_id, status, outcome, summary, error, worker_pid, ended_at) "\n'
            "        \"VALUES (?, 'completed', 'completed', ?, NULL, ?, 1000.0)\",\n"
            "        (card_id, summary, os.getpid()),\n"
            "    )\n"
            "    conn.execute(\n"
            "        \"UPDATE tasks SET status = 'done', completed_at = 1000.0, current_run_id = ?, worker_pid = NULL WHERE id = ?\",\n"
            "        (cur.lastrowid, card_id),\n"
            "    )\n"
            "    conn.execute(\"INSERT INTO task_events (task_id, kind) VALUES (?, 'claimed')\", (card_id,))\n"
            "    conn.execute(\"INSERT INTO task_events (task_id, kind) VALUES (?, 'completed')\", (card_id,))\n"
            "    conn.commit()\n"
            "finally:\n"
            "    conn.close()\n"
            "time.sleep(0.3)\n"
        )

        with harness.LoopbackCardModel() as model:

            def _fake_breakaway_dispatch(db_path: Path):
                kwargs: dict = {
                    "stdin": subprocess.DEVNULL,
                    "stdout": subprocess.DEVNULL,
                    "stderr": subprocess.DEVNULL,
                    "close_fds": True,
                    "env": self._safe_child_env(),
                }
                if os.name == "nt":
                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                worker = subprocess.Popen(
                    [sys.executable, "-B", "-c", worker_script, str(db_path), cards["researcher"], model.base_url, harness.HANDOFF_SUMMARY],
                    **kwargs,
                )
                self.addCleanup(harness.stop_pid, worker.pid, proc=worker, timeout=5.0)
                worker_holder["proc"] = worker
                return types.SimpleNamespace(
                    spawned=[(cards["researcher"], "resea-desk", str(self.helper_home))],
                    auto_blocked=[],
                    worker_pids=[worker.pid],
                    worker_procs={worker.pid: worker},
                )

            outcome = harness.run_first_card_e2e(
                card_id=cards["researcher"],
                helper_id="resea-desk",
                helper_home=self.helper_home,
                hermes_root=self.root,
                lock_dir=self.lock_dir,
                log_path=self.log_path,
                model=model,
                env=self._safe_child_env(),
                gateway_cls=self._make_real_process_gateway_cls(gw_holder),
                dispatch_fn=_fake_breakaway_dispatch,
                card_timeout=10.0,
                worker_exit_timeout=5.0,
            )

        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["mode"], "gateway")
        self.assertEqual(outcome["mode_label"], "breakaway")
        self.assertEqual(outcome["status"], "done")
        self.assertGreaterEqual(outcome["worker_calls"], 1)
        self.assertGreaterEqual(outcome["complete_tool_calls"], 1)
        gw_pid = gw_holder["proc"].pid
        worker_pid = worker_holder["proc"].pid
        self.assertIn(gw_pid, outcome["started_pids"])
        self.assertIn(worker_pid, outcome["started_pids"])
        self.assertEqual(outcome["surviving_pids"], [])
        self.assertFalse(harness.pid_alive(gw_pid), f"gateway pid {gw_pid} survived")
        self.assertFalse(harness.pid_alive(worker_pid), f"worker pid {worker_pid} survived")
        self.assertEqual(harness.live_sandbox_gateway_pids(self.helper_home, self.root), [])

        researcher = harness.read_card_state(self.db_path, cards["researcher"])
        self.assertEqual((researcher["task"] or {}).get("status"), "done")
        self.assertIsNotNone((researcher["task"] or {}).get("completed_at"))
        self.assertEqual((researcher["run"] or {}).get("outcome"), "completed")
        self.assertIn("completed", researcher["events"])
        self._assert_other_four_cards_untouched(self.db_path, cards)

    def test_fallback_path_completes_only_researcher_stops_all_pids_and_reports_fallback_mode(self):
        cards = self._make_full_team_db()
        gw_holder: dict[str, subprocess.Popen] = {}
        worker_holder: dict[str, subprocess.Popen] = {}
        fallback_pids: list[int] = []
        primary_stopped_before_fallback: list[bool] = []
        fallback_script = (
            "import json, os, sqlite3, sys, urllib.request\n"
            "db_path, card_id, model_url, summary = sys.argv[1:5]\n"
            "print(f'FALLBACK_PID={os.getpid()}')\n"
            "req = urllib.request.Request(\n"
            "    model_url + '/chat/completions',\n"
            "    data=json.dumps({\n"
            "        'model': 'tiny-local',\n"
            "        'messages': [{'role': 'user', 'content': 'work kanban task ' + card_id}],\n"
            "        'tools': [{'type': 'function', 'function': {'name': 'kanban_complete'}}],\n"
            "        'stream': False,\n"
            "    }).encode('utf-8'),\n"
            "    headers={'Content-Type': 'application/json'},\n"
            "    method='POST',\n"
            ")\n"
            "with urllib.request.urlopen(req, timeout=5) as res:\n"
            "    res.read()\n"
            "conn = sqlite3.connect(db_path)\n"
            "try:\n"
            "    conn.execute(\"UPDATE tasks SET status = 'ready', claim_lock = NULL, worker_pid = NULL WHERE id = ?\", (card_id,))\n"
            "    cur = conn.execute(\n"
            '        "INSERT INTO task_runs (task_id, status, outcome, summary, error, worker_pid, ended_at) "\n'
            "        \"VALUES (?, 'completed', 'completed', ?, NULL, ?, 1000.0)\",\n"
            "        (card_id, summary, os.getpid()),\n"
            "    )\n"
            "    conn.execute(\n"
            "        \"UPDATE tasks SET status = 'done', completed_at = 1000.0, current_run_id = ?, worker_pid = NULL WHERE id = ?\",\n"
            "        (cur.lastrowid, card_id),\n"
            "    )\n"
            "    conn.execute(\"INSERT INTO task_events (task_id, kind) VALUES (?, 'claimed')\", (card_id,))\n"
            "    conn.execute(\"INSERT INTO task_events (task_id, kind) VALUES (?, 'completed')\", (card_id,))\n"
            "    conn.commit()\n"
            "finally:\n"
            "    conn.close()\n"
        )

        with harness.LoopbackCardModel() as model:

            def _breakaway_failing_dispatch(db_path: Path):
                worker = self._spawn_sleeper(30.0)
                worker_holder["proc"] = worker
                conn = sqlite3.connect(db_path)
                try:
                    conn.execute("UPDATE tasks SET status = 'blocked', worker_pid = ? WHERE id = ?", (worker.pid, cards["researcher"]))
                    conn.commit()
                finally:
                    conn.close()
                return types.SimpleNamespace(
                    spawned=[(cards["researcher"], "resea-desk", str(self.helper_home))],
                    auto_blocked=[],
                    worker_pids=[worker.pid],
                    worker_procs={worker.pid: worker},
                )

            def _fallback_subprocess(reason: str) -> tuple[bool, str]:
                primary_stopped_before_fallback.append(not harness.pid_alive(gw_holder["proc"].pid) and not harness.pid_alive(worker_holder["proc"].pid))
                fb_out = self.root / "fallback.stdout.log"
                fb_err = self.root / "fallback.stderr.log"
                rc, timed_out = harness.run_bounded_subprocess(
                    [sys.executable, "-B", "-c", fallback_script, str(self.db_path), cards["researcher"], model.base_url, harness.HANDOFF_SUMMARY],
                    env=self._safe_child_env(),
                    timeout=15.0,
                    stdout_path=fb_out,
                    stderr_path=fb_err,
                )
                self.assertFalse(timed_out, "fallback subprocess timed out")
                stdout_text = fb_out.read_text(encoding="utf-8", errors="replace") if fb_out.is_file() else ""
                for line in stdout_text.splitlines():
                    if line.startswith("FALLBACK_PID="):
                        fallback_pids.append(int(line.split("=", 1)[1]))
                return rc == 0, f"rc={rc} reason={reason[:120]}"

            with mock.patch.object(harness, "_read_worker_log_tail", return_value="Gateway inaccessible: windows_breakaway_unavailable (WinError 5)"):
                outcome = harness.run_first_card_e2e(
                    card_id=cards["researcher"],
                    helper_id="resea-desk",
                    helper_home=self.helper_home,
                    hermes_root=self.root,
                    lock_dir=self.lock_dir,
                    log_path=self.log_path,
                    model=model,
                    env=self._safe_child_env(),
                    gateway_cls=self._make_real_process_gateway_cls(gw_holder),
                    dispatch_fn=_breakaway_failing_dispatch,
                    fallback_runner=_fallback_subprocess,
                    card_timeout=5.0,
                    worker_exit_timeout=0.3,
                )

        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["mode"], "in_process_fallback")
        self.assertEqual(outcome["mode_label"], "fallback")
        self.assertEqual(outcome["status"], "done")
        self.assertIn(harness.BREAKAWAY_MARKER, outcome["fallback_reason"])
        self.assertGreaterEqual(outcome["worker_calls"], 1)
        self.assertGreaterEqual(outcome["complete_tool_calls"], 1)
        self.assertEqual(primary_stopped_before_fallback, [True], "primary gateway and worker must stop before fallback runs")
        self.assertEqual(len(fallback_pids), 1)
        gw_pid = gw_holder["proc"].pid
        worker_pid = worker_holder["proc"].pid
        fb_pid = fallback_pids[0]
        self.assertIn(gw_pid, outcome["started_pids"])
        self.assertIn(worker_pid, outcome["started_pids"])
        self.assertEqual(outcome["surviving_pids"], [])
        self.assertFalse(harness.pid_alive(gw_pid), f"gateway pid {gw_pid} survived")
        self.assertFalse(harness.pid_alive(worker_pid), f"worker pid {worker_pid} survived")
        self.assertFalse(harness.pid_alive(fb_pid), f"fallback subprocess pid {fb_pid} survived")
        self.assertEqual(harness.live_sandbox_gateway_pids(self.helper_home, self.root), [])

        researcher = harness.read_card_state(self.db_path, cards["researcher"])
        self.assertEqual((researcher["task"] or {}).get("status"), "done")
        self.assertIsNotNone((researcher["task"] or {}).get("completed_at"))
        self.assertEqual((researcher["run"] or {}).get("outcome"), "completed")
        self.assertIn("completed", researcher["events"])
        self._assert_other_four_cards_untouched(self.db_path, cards)

    def test_phase_first_card_emits_ok_mode_line_for_both_breakaway_and_fallback(self):
        contract = _load("mint_e2e_contract_under_test", "hermes/tests/contract/run_mint_e2e_contract.py")
        sandbox = self.root / "e2e-sb"
        hermes_root = sandbox / "appdata" / "Local" / "hermes"
        chief_home = hermes_root / "profiles" / "chief"
        helper_home = hermes_root / "profiles" / "resea-desk"
        payload = sandbox / "payload"
        for folder in (chief_home, helper_home, sandbox / "tmp", payload):
            folder.mkdir(parents=True, exist_ok=True)
        (payload / "manifest.json").write_text(json.dumps({"runtime": {"sitePackages": "site", "repoDir": "repo"}}), encoding="utf-8")
        (chief_home / "config.yaml").write_text("model:\n  provider: local-model\n", encoding="utf-8", newline="\n")
        original_helper_cfg = "providers:\n  local-model:\n    base_url: http://127.0.0.1:9/v1\nmodel:\n  provider: local-model\n"
        (helper_home / "config.yaml").write_text(original_helper_cfg, encoding="utf-8", newline="\n")
        original_helper_bytes = (helper_home / "config.yaml").read_bytes()
        db_path = hermes_root / "kanban.db"
        fake_role_packs = types.SimpleNamespace(
            setup_view=lambda _hid, _home: {"probation": "passed"},
            first_card_state=lambda _cid: "passed",
        )
        isolation_seen: list[bool] = []

        def _make_fake_run(card_id: str, mode: str):
            def _fake_run(**_kwargs):
                in_flight_text = (helper_home / "config.yaml").read_text(encoding="utf-8")
                isolation_seen.append("standalone: true" in in_flight_text and "dispatch_in_gateway: false" in in_flight_text)
                proc = self._spawn_sleeper(10.0)
                harness.stop_pid(proc.pid, proc=proc, timeout=5.0)
                _mark_card_done(db_path, card_id)
                return {
                    "ok": True,
                    "mode": mode,
                    "mode_label": harness.first_card_mode_label(mode),
                    "card_id": card_id,
                    "status": "done",
                    "spawned": True,
                    "worker_calls": 1,
                    "complete_tool_calls": 1,
                    "judge_calls": 1,
                    "fallback_reason": "" if mode == "gateway" else "windows_breakaway_unavailable",
                    "detail": "ok",
                    "started_pids": [proc.pid],
                    "surviving_pids": [],
                }

            return _fake_run

        real_check_second_card = harness.check_second_card_dispatchable

        def _check_second_card_with_stub_probe(path: Path, **kw):
            return real_check_second_card(path, **kw, dispatch_probe=lambda _db, hid: (True, f"spawned second card for {hid}"))

        for transport, expected_label, host_breakaway in (
            ("gateway", "breakaway", "1"),
            ("in_process_fallback", "fallback", "0"),
        ):
            self.db_path = db_path
            cards = self._make_full_team_db()
            (sandbox / "tmp" / "e2e-state.json").write_text(json.dumps({"cards": cards}), encoding="utf-8")
            contract.failures.clear()
            isolation_seen.clear()

            env_patch = {
                "HERMES_HOME": str(chief_home),
                "E2E_SANDBOX": str(sandbox),
                "E2E_PAYLOAD": str(payload),
                "COMPAT_WINDOWS_BREAKAWAY_AVAILABLE": host_breakaway,
            }
            buf = io.StringIO()
            with (
                mock.patch.dict(os.environ, env_patch, clear=False),
                mock.patch.object(contract, "bridge", return_value=lambda mod: fake_role_packs if mod == "role_packs" else None),
                mock.patch.object(contract, "_load_first_card_harness", return_value=harness),
                mock.patch.object(harness, "run_first_card_e2e", side_effect=_make_fake_run(cards["researcher"], transport)),
                mock.patch.object(harness, "check_second_card_dispatchable", side_effect=_check_second_card_with_stub_probe),
                contextlib.redirect_stdout(buf),
            ):
                contract.phase_first_card()

            lines = buf.getvalue().splitlines()
            self.assertEqual(contract.failures, [], lines)
            self.assertEqual(isolation_seen, [True], "with_helper_gateway_isolation must wrap HelperGateway during phase_first_card")
            self.assertEqual((helper_home / "config.yaml").read_bytes(), original_helper_bytes)
            self.assertIn("ok   researcher: minted config stays non-standalone before first-card run", lines)
            self.assertIn("ok   researcher: first-card run restores helper config.yaml byte-for-byte", lines)
            self.assertIn("ok   researcher: a second ready card stays eligible for chief's gateway dispatcher", lines)
            expected_ok_line = f"ok   first-card run mode: {expected_label} (transport={transport}, host_breakaway={host_breakaway})"
            self.assertIn(expected_ok_line, lines)
            self.assertIn("ok   first-card run leaves the other helpers' cards untouched", lines)
            self._assert_other_four_cards_untouched(db_path, cards)

    def test_second_card_dispatchable_after_first_card_completes(self):
        """Proves Chief's embedded kanban dispatcher picks up a helper's SECOND ready card after card 1 finishes."""
        cards = self._make_full_team_db()
        _mark_card_done(self.db_path, cards["researcher"])
        # Mirror Hermes's priority + created_at ordering columns so we can test 1-slot cap ordering against older siblings.
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("ALTER TABLE tasks ADD COLUMN priority INTEGER DEFAULT 0")
            conn.execute("ALTER TABLE tasks ADD COLUMN created_at REAL DEFAULT 1.0")
            conn.commit()
        finally:
            conn.close()
        (self.chief_home / "config.yaml").write_text("gateway:\n  standalone: true\nmodel:\n  provider: local-model\n", encoding="utf-8", newline="\n")
        (self.helper_home / "config.yaml").write_text("model:\n  provider: local-model\n", encoding="utf-8", newline="\n")

        fake_pkg = types.ModuleType("hermes_cli")
        fake_connect = types.ModuleType("hermes_cli.kanban_db_connect")
        fake_connect.connect = lambda path: sqlite3.connect(path)  # type: ignore[attr-defined]
        seen_priorities: list[int] = []

        def _create_task(conn, *, title, body=None, assignee=None, priority=0, **_kw):
            cid = "t_second_probe"
            seen_priorities.append(int(priority))
            conn.execute(
                "INSERT INTO tasks (id, status, assignee, claim_lock, worker_pid, completed_at, current_run_id, last_failure_error, goal_max_turns, priority, created_at) "
                "VALUES (?, 'ready', ?, NULL, NULL, NULL, NULL, NULL, 8, ?, 999.0)",
                (cid, assignee, int(priority)),
            )
            conn.commit()
            return cid

        fake_kb = types.ModuleType("hermes_cli.kanban_db")
        fake_kb.create_task = _create_task  # type: ignore[attr-defined]

        def _dispatch_once(conn, *, dry_run=False, board=None):
            # Simulate elevated memory pressure (spawn_budget=1) with Hermes's ORDER BY priority DESC, created_at ASC:
            # the temporary second card must sort ahead of older priority=0 sibling cards.
            rows = conn.execute(
                "SELECT id, assignee FROM tasks WHERE status = 'ready' AND claim_lock IS NULL ORDER BY priority DESC, created_at ASC LIMIT 1"
            ).fetchall()
            return types.SimpleNamespace(
                spawned=[(tid, assignee, "") for tid, assignee in rows],
                skipped_nonspawnable=[],
                respawn_guarded=[],
            )

        fake_dispatch = types.ModuleType("hermes_cli.kanban_db_dispatch")
        fake_dispatch.dispatch_once = _dispatch_once  # type: ignore[attr-defined]

        fake_pkg.kanban_db = fake_kb  # type: ignore[attr-defined]
        fake_pkg.kanban_db_dispatch = fake_dispatch  # type: ignore[attr-defined]

        with mock.patch.dict(
            sys.modules,
            {
                "hermes_cli": fake_pkg,
                "hermes_cli.kanban_db": fake_kb,
                "hermes_cli.kanban_db_connect": fake_connect,
                "hermes_cli.kanban_db_dispatch": fake_dispatch,
            },
        ):
            got = harness.check_second_card_dispatchable(
                self.db_path,
                helper_id="resea-desk",
                chief_home=self.chief_home,
                helper_home=self.helper_home,
                hermes_root=self.root,
            )
            self.assertTrue(got["ok"], got)
            self.assertTrue(seen_priorities and seen_priorities[0] > 0, seen_priorities)
            self.assertTrue(got["chiefDispatchEnabled"])
            self.assertTrue(got["helperNonStandalone"])
            self.assertTrue(got["helperDispatchDefault"])
            self.assertTrue(got["secondCardPickedUp"])
            # Probe card must be cleaned up so the board holds only the original 5 cards.
            conn = sqlite3.connect(self.db_path)
            try:
                remaining = {r[0] for r in conn.execute("SELECT id FROM tasks").fetchall()}
            finally:
                conn.close()
            self.assertNotIn("t_second_probe", remaining)

            # Negative control: persisted standalone=true or dispatch_in_gateway=false on helper fails the check.
            (self.helper_home / "config.yaml").write_text(
                "gateway:\n  standalone: true\nkanban:\n  dispatch_in_gateway: false\n",
                encoding="utf-8",
                newline="\n",
            )
            bad_helper = harness.check_second_card_dispatchable(
                self.db_path,
                helper_id="resea-desk",
                chief_home=self.chief_home,
                helper_home=self.helper_home,
                hermes_root=self.root,
            )
            self.assertFalse(bad_helper["ok"])
            self.assertFalse(bad_helper["helperNonStandalone"])
            self.assertFalse(bad_helper["helperDispatchDefault"])

            # Negative control: Chief disabling dispatch_in_gateway fails the check.
            (self.helper_home / "config.yaml").write_text("model:\n  provider: local-model\n", encoding="utf-8", newline="\n")
            (self.chief_home / "config.yaml").write_text("kanban:\n  dispatch_in_gateway: false\n", encoding="utf-8", newline="\n")
            bad_chief = harness.check_second_card_dispatchable(
                self.db_path,
                helper_id="resea-desk",
                chief_home=self.chief_home,
                helper_home=self.helper_home,
                hermes_root=self.root,
            )
            self.assertFalse(bad_chief["ok"])
            self.assertFalse(bad_chief["chiefDispatchEnabled"])

    def test_spawned_children_do_not_inherit_parent_stdio_pipes(self):
        """Proves HelperGateway.start() never leaks the parent's stdout/stderr pipes to a surviving child."""
        pid_file = self.root / "grandchild.pid"
        harness_path = ROOT / "hermes" / "tests" / "contract" / "first_card_harness.py"
        parent_script = (
            "import importlib.util, os, subprocess, sys\n"
            "from pathlib import Path\n"
            "harness_path, helper_home, hermes_root, lock_dir, log_path, pid_file = sys.argv[1:7]\n"
            "spec = importlib.util.spec_from_file_location('fch', harness_path)\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "def _spawn(_cmd, **kw):\n"
            "    return subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(15.0)'], **kw)\n"
            "gw = mod.HelperGateway(\n"
            "    python_exe=sys.executable,\n"
            "    helper_home=Path(helper_home),\n"
            "    hermes_root=Path(hermes_root),\n"
            "    lock_dir=Path(lock_dir),\n"
            "    log_path=Path(log_path),\n"
            "    env=dict(os.environ),\n"
            "    popen_fn=_spawn,\n"
            ")\n"
            "gw.start()\n"
            "Path(pid_file).write_text(str(gw.proc.pid), encoding='utf-8')\n"
            "print('PARENT_DONE', flush=True)\n"
        )

        def _cleanup_grandchild() -> None:
            if pid_file.is_file():
                with contextlib.suppress(OSError, ValueError):
                    gpid = int(pid_file.read_text(encoding="utf-8").strip())
                    if gpid > 0:
                        harness.stop_pid(gpid, timeout=5.0)

        self.addCleanup(_cleanup_grandchild)
        kwargs: dict = {
            "env": self._safe_child_env(),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "close_fds": True,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        parent = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-c",
                parent_script,
                str(harness_path),
                str(self.helper_home),
                str(self.root),
                str(self.lock_dir),
                str(self.log_path),
                str(pid_file),
            ],
            **kwargs,
        )
        self.addCleanup(harness.stop_pid, parent.pid, proc=parent, timeout=5.0)
        t0 = time.monotonic()
        try:
            out, err = parent.communicate(timeout=5.0)
        except subprocess.TimeoutExpired:
            harness.stop_pid(parent.pid, proc=parent, timeout=5.0)
            _cleanup_grandchild()
            self.fail("parent communicate() timed out: spawned child inherited parent stdout/stderr pipes")
        elapsed = time.monotonic() - t0
        self.assertEqual(parent.returncode, 0, err)
        self.assertIn("PARENT_DONE", out)
        self.assertLess(elapsed, 5.0)
        child_pid = int(pid_file.read_text(encoding="utf-8").strip())
        self.assertTrue(harness.pid_alive(child_pid), "grandchild must still be alive after parent communicate() returns")
        self.assertTrue(harness.stop_pid(child_pid, timeout=5.0))
        self.assertFalse(harness.pid_alive(child_pid))


class MintE2EContractStaticTests(_BoundedTestCase):
    def test_contract_preserves_item6_guards_and_wires_first_card_phase(self):
        path = ROOT / "hermes" / "tests" / "contract" / "run_mint_e2e_contract.py"
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        funcs = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}

        # Item 6's MCP and third-party plugin write-guard assertions stay intact.
        self.assertIn("mcp__obsidian__append_note", source)
        self.assertIn("other_plugin_write_note", source)
        self.assertIn("phase_first_card", funcs)
        self.assertIn("phase_first_card_fallback_worker", funcs)

        # phase_first_card runs after helper checks and before addback/vault/after.
        orch_src = ast.get_source_segment(source, funcs["orchestrate"]) or ""
        self.assertLess(orch_src.index('child("helper"'), orch_src.index('child("first_card")'))
        self.assertLess(orch_src.index('child("first_card")'), orch_src.index('child("addback")'))

        # phase_helper no longer fakes researcher completion via direct kanban_db.complete_task.
        helper_src = ast.get_source_segment(source, funcs["phase_helper"]) or ""
        self.assertNotIn("complete_task", helper_src)
        self.assertIn("block_task", helper_src)

        # phase_mint checks non-standalone minted config, profiles_to_serve inclusion, bounded goal_max_turns, and Chief's chat notify sub.
        mint_src = ast.get_source_segment(source, funcs["phase_mint"]) or ""
        self.assertIn("dispatch_in_gateway", mint_src)
        self.assertIn("profiles_to_serve", mint_src)
        self.assertIn("goal_max_turns", mint_src)
        self.assertIn("kanban_notify_subs", mint_src)

        # phase_first_card scopes with_helper_gateway_isolation strictly to HelperGateway, asserts byte-for-byte restore,
        # checks second-card dispatchability, logs run mode, cleans up in finally, and asserts sibling cards stay untouched.
        first_card_src = ast.get_source_segment(source, funcs["phase_first_card"]) or ""
        self.assertIn("with_helper_gateway_isolation", first_card_src)
        self.assertIn("restores helper config.yaml byte-for-byte", first_card_src)
        self.assertIn("check_second_card_dispatchable", first_card_src)
        self.assertIn("first-card run mode:", first_card_src)
        self.assertIn("first-card run leaves the other helpers' cards untouched", first_card_src)
        self.assertIn("finally:", first_card_src)


if __name__ == "__main__":
    unittest.main()
