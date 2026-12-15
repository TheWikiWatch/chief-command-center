"""Test-only harness for running a minted helper's first kanban card end to end in the compat sandbox.

Why this exists (verified against Hermes 1.0.3):
- ``hermes_cli/kanban_db_dispatch.py`` (``_default_spawn``) spawns ``-m hermes_cli.kanban_worker_client`` without
  ``CREATE_BREAKAWAY_FROM_JOB``.
- ``hermes_cli/kanban_worker_client.py`` calls ``connect_gateway()`` -> ``ensure_gateway_runtime()``.
- When no gateway is serving the helper profile yet, ``ensure_gateway_runtime()`` calls
  ``hermes_cli/gateway_runtime_start.py:spawn_unmanaged_gateway()``, which passes ``CREATE_BREAKAWAY_FROM_JOB``
  and raises ``RuntimeStartError("windows_breakaway_unavailable")`` whenever an enclosing Windows Job Object
  forbids breakaway (e.g. a CI runner or test harness job).
- Starting a scoped, foreground, non-breakaway ``--sessions-only`` gateway for the helper profile lets
  ``discover_gateway_endpoint()`` return ``state == "ready"`` immediately, so ``kanban_worker_client`` submits
  ``kanban.run`` -> ``gateway/session_kanban.py`` -> ``agent.managed_worker`` end to end without ever calling
  ``spawn_unmanaged_gateway()`` or triggering ``windows_breakaway_unavailable``.
- If a locked-down test host still refuses the local gateway transport, a clearly marked **test-only**
  in-process fallback runs Hermes's real ``AIAgent`` + worker plugins (``vault_guard``, ``skill_events``) +
  ``kanban_complete`` + goal-mode judge loop against the same local loopback test model.

Never used in production; tests and contract runners only. Zero network, zero external writes.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

MODEL_ID = "tiny-local"
HANDOFF_SUMMARY = "Done: sources attached; both acceptance checks pass."
BREAKAWAY_MARKER = "windows_breakaway_unavailable"


def first_card_mode_label(mode: object) -> str:
    """Map ``run_first_card_e2e``'s transport mode to the contract log label (``breakaway`` or ``fallback``)."""
    return "breakaway" if mode == "gateway" else "fallback"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _text(content: Any) -> str:
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return str(content or "")


def _is_goal_judge_request(messages: list[dict[str, Any]]) -> bool:
    for msg in messages:
        role = msg.get("role")
        body = _text(msg.get("content"))
        if role == "system" and "strict judge evaluating whether an autonomous agent" in body:
            return True
        if role == "user" and "Is the goal satisfied" in body and "Agent's most recent response:" in body:
            return True
    return False


def _direct_tool_names(tools: Any) -> set[str]:
    names: set[str] = set()
    if not isinstance(tools, list):
        return names
    for item in tools:
        if not isinstance(item, dict):
            continue
        fn = item.get("function")
        if isinstance(fn, dict) and isinstance(fn.get("name"), str):
            names.add(fn["name"])
    return names


def _build_complete_tool_call(direct_tools: set[str], summary: str = HANDOFF_SUMMARY) -> dict[str, Any]:
    """Call ``kanban_complete`` directly when eager, or via ``tool_call`` when deferred."""
    if "kanban_complete" in direct_tools or "tool_call" not in direct_tools:
        return {
            "id": "call_kanban_complete",
            "type": "function",
            "function": {"name": "kanban_complete", "arguments": json.dumps({"summary": summary})},
        }
    return {
        "id": "call_kanban_complete",
        "type": "function",
        "function": {
            "name": "tool_call",
            "arguments": json.dumps({"calls": [{"name": "kanban_complete", "arguments": {"summary": summary}}]}),
        },
    }


class _QuietServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    block_on_close = False

    def handle_error(self, request: Any, client_address: Any) -> None:
        if isinstance(sys.exc_info()[1], (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class LoopbackCardModel:
    """Deterministic OpenAI-compatible loopback server for a helper's first kanban card (no key, no network)."""

    def __init__(self, summary: str = HANDOFF_SUMMARY, model: str = MODEL_ID) -> None:
        self.summary = summary
        self.model = model
        self._lock = threading.Lock()
        self.worker_calls = 0
        self.judge_calls = 0
        self.complete_tool_calls = 0
        self.requests: list[dict[str, Any]] = []
        self._server: _QuietServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def start(self) -> LoopbackCardModel:
        owner = self

        class _Handler(BaseHTTPRequestHandler):
            timeout = 10.0

            def log_message(self, *args: Any) -> None:
                pass

            def _send_json(self, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _reply(self, message: dict[str, Any], finish: str, stream: bool) -> None:
                if not stream:
                    self._send_json(
                        {
                            "id": "chatcmpl-card-test",
                            "object": "chat.completion",
                            "created": int(time.time()),
                            "model": owner.model,
                            "choices": [{"index": 0, "finish_reason": finish, "message": message}],
                            "usage": {"prompt_tokens": 8, "completion_tokens": 8, "total_tokens": 16},
                        }
                    )
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                base_chunk = {
                    "id": "chatcmpl-card-stream",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": owner.model,
                }
                if message.get("tool_calls"):
                    delta = {"role": "assistant", "tool_calls": [{"index": i, **call} for i, call in enumerate(message["tool_calls"])]}
                    frame = {**base_chunk, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
                    self.wfile.write(f"data: {json.dumps(frame)}\n\n".encode())
                    self.wfile.flush()
                content = message.get("content")
                if content:
                    frame = {**base_chunk, "choices": [{"index": 0, "delta": {"role": "assistant", "content": str(content)}, "finish_reason": None}]}
                    self.wfile.write(f"data: {json.dumps(frame)}\n\n".encode())
                    self.wfile.flush()
                done = {**base_chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(done)}\n\ndata: [DONE]\n\n".encode())
                self.wfile.flush()

            def do_GET(self) -> None:
                if self.path.rstrip("/").endswith("/models"):
                    self._send_json({"object": "list", "data": [{"id": owner.model, "object": "model"}]})
                else:
                    self.send_error(404)

            def do_POST(self) -> None:
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    self.send_error(404)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    req = json.loads(raw or b"{}")
                except ValueError:
                    self.send_error(400)
                    return
                messages = req.get("messages") or []
                stream = bool(req.get("stream"))
                direct_tools = _direct_tool_names(req.get("tools"))

                if _is_goal_judge_request(messages):
                    with owner._lock:
                        owner.judge_calls += 1
                        owner.requests.append({"kind": "judge", "messages": len(messages)})
                    verdict = json.dumps({"verdict": "done", "reason": "Acceptance checks satisfied with evidence."})
                    self._reply({"role": "assistant", "content": verdict}, "stop", stream)
                    return

                joined_user = " ".join(_text(m.get("content")) for m in messages if m.get("role") == "user")
                is_worker_turn = bool(direct_tools) or "work kanban task" in joined_user or "# Kanban task" in joined_user
                if not is_worker_turn:
                    # Auxiliary non-tool calls (e.g. session auto-title) get a plain short text reply.
                    with owner._lock:
                        owner.requests.append({"kind": "aux", "messages": len(messages)})
                    self._reply({"role": "assistant", "content": "Helper first card"}, "stop", stream)
                    return

                tool_results = sum(1 for msg in messages if msg.get("role") == "tool")
                with owner._lock:
                    owner.worker_calls += 1
                    owner.requests.append({"kind": "worker", "tool_results": tool_results, "has_kanban_complete": "kanban_complete" in direct_tools})

                if tool_results == 0:
                    call = _build_complete_tool_call(direct_tools, owner.summary)
                    with owner._lock:
                        owner.complete_tool_calls += 1
                    self._reply({"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls", stream)
                    return

                self._reply({"role": "assistant", "content": owner.summary}, "stop", stream)

        self._server = _QuietServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.1},
            name="compat-loopback-card-model",
            daemon=True,
        )
        try:
            self._thread.start()
        except Exception:
            with contextlib.suppress(OSError):
                self._server.server_close()
            self._server = None
            self._thread = None
            raise
        return self

    def stop(self) -> None:
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
        if server is not None:
            try:
                if thread is not None and thread.is_alive():
                    stopper = threading.Thread(target=server.shutdown, name="compat-loopback-card-model-stop", daemon=True)
                    stopper.start()
                    stopper.join(timeout=5.0)
            finally:
                with contextlib.suppress(OSError):
                    server.server_close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=5.0)

    def __enter__(self) -> LoopbackCardModel:
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()


def rewrite_endpoint_url(config_text: str, old_url: str, new_url: str) -> str:
    """Replace *old_url* with *new_url* in a profile config YAML text; raises if *old_url* is absent."""
    if old_url not in config_text:
        raise ValueError(f"expected endpoint URL {old_url!r} not found in helper config")
    return config_text.replace(old_url, new_url)


@contextlib.contextmanager
def with_helper_model_url(helper_config_path: Path, old_url: str, new_url: str):
    """Temporarily point a helper's ``config.yaml`` at the loopback test model and restore exact bytes on exit."""
    original = helper_config_path.read_bytes()
    updated = rewrite_endpoint_url(original.decode("utf-8"), old_url, new_url)
    helper_config_path.write_text(updated, encoding="utf-8", newline="\n")
    try:
        yield
    finally:
        helper_config_path.write_bytes(original)


@contextlib.contextmanager
def with_dispatch_profiles(chief_config_path: Path, profiles: list[str]):
    """Temporarily scope ``kanban.dispatch_profiles`` in ``chief/config.yaml`` and restore exact bytes on exit."""
    import yaml

    original = chief_config_path.read_bytes()
    cfg = yaml.safe_load(original.decode("utf-8")) or {}
    raw_kanban = cfg.get("kanban")
    kanban: dict[str, Any] = dict(raw_kanban) if isinstance(raw_kanban, dict) else {}
    kanban["dispatch_profiles"] = list(profiles)
    cfg["kanban"] = kanban
    chief_config_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8", newline="\n")
    try:
        yield
    finally:
        chief_config_path.write_bytes(original)


@contextlib.contextmanager
def with_helper_gateway_isolation(helper_config_path: Path):
    """Temporarily mark a helper profile standalone with its embedded kanban dispatcher off, restoring exact bytes on exit.

    In Hermes 1.0.3, starting ``gateway run --force --sessions-only`` on a named profile without
    ``gateway.standalone: true`` lets ``resolve_multiplex_mode`` fold the whole sandbox root and persist
    ``gateway.multiplex_profiles: true`` into ``<root>/config.yaml``. Setting ``gateway.standalone: true`` and
    ``kanban.dispatch_in_gateway: false`` keeps the helper gateway strictly scoped to its own profile and prevents
    ``ensure_gateway_runtime(helper_home)`` from ever cold-starting a detached root multiplexer gateway.
    """
    import yaml

    original = helper_config_path.read_bytes()
    cfg = yaml.safe_load(original.decode("utf-8")) or {}
    raw_gw = cfg.get("gateway")
    gw_cfg: dict[str, Any] = dict(raw_gw) if isinstance(raw_gw, dict) else {}
    gw_cfg["standalone"] = True
    cfg["gateway"] = gw_cfg
    raw_kanban = cfg.get("kanban")
    kanban_cfg: dict[str, Any] = dict(raw_kanban) if isinstance(raw_kanban, dict) else {}
    kanban_cfg["dispatch_in_gateway"] = False
    cfg["kanban"] = kanban_cfg
    helper_config_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8", newline="\n")
    try:
        yield
    finally:
        helper_config_path.write_bytes(original)


def _read_tail(path: Path, limit: int = 1200) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-limit:].strip()
    except OSError:
        return ""


def _read_gateway_pid(home: Path) -> int:
    try:
        return int(json.loads((home / "gateway.pid").read_text(encoding="utf-8")).get("pid") or 0)
    except (OSError, ValueError, AttributeError):
        return 0


def pid_alive(pid: int) -> bool:
    """Return True if *pid* is currently running. Never calls ``os.kill(pid, 0)`` on Windows."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            invalid_handle = ctypes.c_void_p(-1).value
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
            kernel32.WaitForSingleObject.restype = wintypes.DWORD
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = wintypes.BOOL
            process_query_limited_information, synchronize = 0x1000, 0x100000
            wait_timeout, error_access_denied = 0x00000102, 5
            handle = kernel32.OpenProcess(process_query_limited_information | synchronize, False, pid)
            if not handle or handle == invalid_handle:
                return ctypes.get_last_error() == error_access_denied
            try:
                return kernel32.WaitForSingleObject(handle, 0) == wait_timeout
            finally:
                kernel32.CloseHandle(handle)
        except (OSError, AttributeError):
            return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _proc_exited(pid: int, proc: Any = None) -> bool:
    if proc is not None:
        with contextlib.suppress(Exception):
            return proc.poll() is not None
    return not pid_alive(pid)


def wait_for_pids_exit(
    pids: Iterable[int],
    *,
    procs: Mapping[int, Any] | None = None,
    timeout: float = 15.0,
    poll_interval: float = 0.2,
) -> list[int]:
    """Wait up to *timeout* seconds for every PID in *pids* to exit cleanly. Returns PIDs still alive."""
    targets = sorted({int(p) for p in pids if isinstance(p, int) and not isinstance(p, bool) and p > 0 and p != os.getpid()})
    if not targets:
        return []
    proc_map = procs or {}
    deadline = time.monotonic() + max(timeout, 0.0)
    while True:
        _reap_live_workers()
        alive = [p for p in targets if not _proc_exited(p, proc_map.get(p))]
        if not alive or time.monotonic() >= deadline:
            return alive
        time.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))


def _win32_descendant_pids(root_pid: int) -> list[int]:
    """Return descendant PIDs of *root_pid* on Windows via Toolhelp32 (bottom-up), never spawning taskkill."""
    if os.name != "nt" or root_pid <= 0:
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class _ProcessEntry32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        th32cs_snapprocess = 0x00000002
        invalid_handle = ctypes.c_void_p(-1).value
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry32W)]
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry32W)]
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = wintypes.BOOL

        snap = kernel32.CreateToolhelp32Snapshot(th32cs_snapprocess, 0)
        if not snap or snap == invalid_handle:
            return []
        children_by_parent: dict[int, list[int]] = {}
        try:
            entry = _ProcessEntry32W()
            entry.dwSize = ctypes.sizeof(entry)
            deadline = time.monotonic() + 5.0
            seen_entries = 0
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
            while ok and seen_entries < 100_000 and time.monotonic() < deadline:
                seen_entries += 1
                children_by_parent.setdefault(int(entry.th32ParentProcessID), []).append(int(entry.th32ProcessID))
                ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)

        ordered: list[int] = []
        seen = {root_pid, os.getpid()}
        queue = [root_pid]
        while queue:
            parent = queue.pop(0)
            for child in children_by_parent.get(parent, ()):
                if child > 0 and child not in seen:
                    seen.add(child)
                    ordered.append(child)
                    queue.append(child)
        ordered.reverse()
        return ordered
    except (OSError, AttributeError):
        return []


def _win32_terminate_pid(pid: int) -> bool:
    """Terminate one Windows process directly via kernel32 ``TerminateProcess`` (strictly by PID)."""
    if os.name != "nt" or pid <= 0 or pid == os.getpid():
        return False
    try:
        import ctypes
        from ctypes import wintypes

        invalid_handle = ctypes.c_void_p(-1).value
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, wintypes.UINT]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = wintypes.BOOL
        process_terminate, synchronize = 0x0001, 0x100000
        handle = kernel32.OpenProcess(process_terminate | synchronize, False, pid)
        if not handle or handle == invalid_handle:
            return False
        try:
            return bool(kernel32.TerminateProcess(handle, 1))
        finally:
            kernel32.CloseHandle(handle)
    except (OSError, AttributeError):
        return False


def _close_proc_streams(proc: Any) -> None:
    if proc is None:
        return
    for attr in ("stdin", "stdout", "stderr"):
        stream = getattr(proc, attr, None)
        if stream is not None:
            with contextlib.suppress(OSError, ValueError):
                stream.close()


def stop_pid(pid: int, *, proc: Any = None, timeout: float = 10.0) -> bool:
    """Terminate one owned process strictly by PID (never global stop) and verify it exits."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or pid == os.getpid():
        return True
    if _proc_exited(pid, proc):
        _close_proc_streams(proc)
        return True
    descendants = _win32_descendant_pids(pid) if os.name == "nt" else []
    if os.name == "nt":
        for child_pid in descendants:
            _win32_terminate_pid(child_pid)
        if proc is not None:
            with contextlib.suppress(OSError):
                proc.kill()
        if not _proc_exited(pid, proc):
            _win32_terminate_pid(pid)
        extra_descendants = [p for p in _win32_descendant_pids(pid) if p not in descendants]
        for child_pid in extra_descendants:
            _win32_terminate_pid(child_pid)
        descendants.extend(extra_descendants)
    else:
        if proc is not None:
            with contextlib.suppress(OSError):
                proc.terminate()
        else:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
        if wait_for_pids_exit([pid], procs={pid: proc} if proc is not None else None, timeout=min(timeout, 2.0), poll_interval=0.1):
            sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)
            if proc is not None:
                with contextlib.suppress(OSError):
                    proc.kill()
            else:
                with contextlib.suppress(OSError):
                    os.kill(pid, sigkill)
    if proc is not None:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            proc.wait(timeout=min(timeout, 5.0))
        _close_proc_streams(proc)
    check_pids = [pid, *descendants]
    return not wait_for_pids_exit(check_pids, procs={pid: proc} if proc is not None else None, timeout=timeout, poll_interval=0.1)


def run_bounded_subprocess(
    cmd: list[str],
    *,
    env: Mapping[str, str] | None = None,
    cwd: str | Path | None = None,
    timeout: float = 30.0,
    stdout_path: Path | None = None,
    stderr_path: Path | None = None,
) -> tuple[int | None, bool]:
    """Run *cmd* with zero inherited stdio/pipes and a hard bounded wait; returns ``(returncode, timed_out)``.

    Redirects stdin to ``DEVNULL``, stdout/stderr to explicit files (closed in parent immediately after ``Popen``)
    or ``DEVNULL``, passes ``close_fds=True`` and ``CREATE_NO_WINDOW`` on Windows, and on ``TimeoutExpired``
    force-stops the child and any Windows descendants via ``stop_pid`` with a bounded wait.
    """
    kwargs: dict[str, Any] = {
        "env": dict(env) if env is not None else None,
        "cwd": str(cwd) if cwd is not None else None,
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with contextlib.ExitStack() as stack:
        if stdout_path is not None:
            stdout_path.parent.mkdir(parents=True, exist_ok=True)
            kwargs["stdout"] = stack.enter_context(open(stdout_path, "w", encoding="utf-8"))
        else:
            kwargs["stdout"] = subprocess.DEVNULL
        if stderr_path is not None:
            stderr_path.parent.mkdir(parents=True, exist_ok=True)
            kwargs["stderr"] = stack.enter_context(open(stderr_path, "w", encoding="utf-8"))
        else:
            kwargs["stderr"] = subprocess.DEVNULL
        proc = subprocess.Popen(cmd, **kwargs)
    try:
        try:
            rc = proc.wait(timeout=timeout)
            return rc, False
        except subprocess.TimeoutExpired:
            stop_pid(proc.pid, proc=proc, timeout=10.0)
            return proc.poll(), True
    finally:
        if proc.poll() is None:
            stop_pid(proc.pid, proc=proc, timeout=5.0)
        _close_proc_streams(proc)


def live_sandbox_gateway_pids(*homes: Path) -> list[int]:
    """Return sorted live PIDs recorded in ``gateway.pid`` under any of the given sandbox homes."""
    alive: set[int] = set()
    for home in homes:
        pid = _read_gateway_pid(home)
        if pid > 0 and pid != os.getpid() and pid_alive(pid):
            alive.add(pid)
    return sorted(alive)


def stop_gateway_at_home(
    home: Path,
    *,
    python_exe: str | Path,
    base_env: dict[str, str],
    proc: Any = None,
) -> list[int]:
    """Stop one sandbox gateway cleanly (planned-stop marker, then strict PID kill) and verify exit.

    Returns any target PIDs still alive after teardown (empty list when clean).
    """
    target_pids: set[int] = set()
    proc_pid = getattr(proc, "pid", None)
    if isinstance(proc_pid, int) and not isinstance(proc_pid, bool) and proc_pid > 0 and proc_pid != os.getpid():
        if proc.poll() is None:
            target_pids.add(proc_pid)
    gw_pid = _read_gateway_pid(home)
    if gw_pid > 0 and gw_pid != os.getpid() and pid_alive(gw_pid):
        target_pids.add(gw_pid)
    if not target_pids:
        return []

    if gw_pid > 0 and gw_pid != os.getpid() and pid_alive(gw_pid):
        marker = "import sys\nfrom gateway.status import write_planned_stop_marker\nsys.exit(0 if write_planned_stop_marker(int(sys.argv[1])) else 1)"
        for _ in (1, 2):
            if proc is not None and proc.poll() is not None and not pid_alive(gw_pid):
                break
            if proc is None and not pid_alive(gw_pid):
                break
            try:
                marker_rc, marker_timed_out = run_bounded_subprocess(
                    [str(python_exe), "-B", "-c", marker, str(gw_pid)],
                    env={**base_env, "HERMES_HOME": str(home)},
                    timeout=20.0,
                )
            except (OSError, subprocess.SubprocessError):
                break
            if marker_timed_out or marker_rc != 0:
                break
            if proc is not None:
                try:
                    proc.wait(timeout=15)
                    if not pid_alive(gw_pid):
                        break
                except subprocess.TimeoutExpired:
                    continue
            elif not wait_for_pids_exit([gw_pid], timeout=15.0, poll_interval=0.25):
                break

    still_alive: list[int] = []
    for pid in sorted(target_pids):
        bound_proc = proc if pid == proc_pid else None
        if not stop_pid(pid, proc=bound_proc, timeout=10.0):
            still_alive.append(pid)
    return still_alive


class HelperGateway:
    """Scoped, foreground, non-breakaway ``--sessions-only`` gateway for one sandbox helper profile.

    Running the helper's gateway as a direct foreground child avoids ``spawn_unmanaged_gateway()``'s
    ``CREATE_BREAKAWAY_FROM_JOB`` call (which fails with ``windows_breakaway_unavailable`` inside a
    breakaway-denying Windows Job Object), while keeping ``kanban.run`` -> ``agent.managed_worker`` 100% live.
    """

    def __init__(
        self,
        *,
        python_exe: str | Path,
        helper_home: Path,
        hermes_root: Path,
        lock_dir: Path,
        log_path: Path,
        env: dict[str, str],
        listen_port: int | None = None,
        discover_fn: Callable[[Path], Any] | None = None,
        popen_fn: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        self.python_exe = str(python_exe)
        self.helper_home = helper_home
        self.hermes_root = hermes_root
        self.lock_dir = lock_dir
        self.log_path = log_path
        self.base_env = dict(env)
        self.listen_port = listen_port or free_port()
        self._discover_fn = discover_fn
        self._popen_fn = popen_fn
        self.proc: Any = None
        self._log_file: Any = None
        self.started_pids: set[int] = set()

    def gateway_env(self) -> dict[str, str]:
        return {
            **self.base_env,
            "HERMES_HOME": str(self.helper_home),
            "HERMES_GATEWAY_LOCK_DIR": str(self.lock_dir),
            "HERMES_KANBAN_HOME": str(self.hermes_root),
            # Disable the helper gateway's own embedded dispatcher so only the contract's explicit dispatch runs.
            "HERMES_KANBAN_DISPATCH_IN_GATEWAY": "0",
        }

    def command(self) -> list[str]:
        return [
            self.python_exe,
            "-B",
            "-m",
            "hermes_cli.main",
            "gateway",
            "run",
            "--force",
            "--quiet",
            "--sessions-only",
            "--listen",
            f"127.0.0.1:{self.listen_port}",
        ]

    def start(self) -> HelperGateway:
        self.lock_dir.mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "w", encoding="utf-8") as log_file:
            kwargs: dict[str, Any] = {
                "env": self.gateway_env(),
                "cwd": str(self.helper_home),
                "stdin": subprocess.DEVNULL,
                "stdout": log_file,
                "stderr": subprocess.STDOUT,
                "close_fds": True,
            }
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self.proc = self._popen_fn(self.command(), **kwargs)
        proc_pid = getattr(self.proc, "pid", None)
        if isinstance(proc_pid, int) and not isinstance(proc_pid, bool) and proc_pid > 0 and self.proc.poll() is None:
            self.started_pids.add(proc_pid)
        return self

    def _discover(self) -> Any:
        if self._discover_fn is not None:
            return self._discover_fn(self.helper_home)
        from hermes_cli.gateway_runtime import discover_gateway_endpoint

        return discover_gateway_endpoint(self.helper_home, timeout=2.0)

    def wait_ready(self, timeout: float = 90.0, poll_interval: float = 0.5) -> tuple[bool, str]:
        deadline = time.monotonic() + max(timeout, 0.0)
        last_state = "absent"
        while time.monotonic() < deadline:
            if self.proc is not None:
                rc = self.proc.poll()
                if rc is not None:
                    tail = _read_tail(self.log_path)
                    return False, f"helper gateway exited early ({rc}): {tail}"
            try:
                observed = self._discover()
                state = getattr(observed, "state", "")
                reason = getattr(observed, "reason_code", "")
                last_state = f"{state}:{reason}" if reason else str(state)
                if state == "ready":
                    return True, "ready"
            except Exception as exc:
                last_state = f"probe_error:{type(exc).__name__}"
            time.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))
        tail = _read_tail(self.log_path)
        return False, f"helper gateway not ready within {timeout:.0f}s (last={last_state}): {tail}"

    def stop(self) -> None:
        proc = self.proc
        try:
            gw_pid = _read_gateway_pid(self.helper_home)
            if gw_pid > 0:
                self.started_pids.add(gw_pid)
            if proc is not None or (gw_pid > 0 and pid_alive(gw_pid)):
                stop_gateway_at_home(
                    self.helper_home,
                    python_exe=self.python_exe,
                    base_env=self.base_env,
                    proc=proc,
                )
        finally:
            if proc is not None:
                proc_pid = getattr(proc, "pid", None)
                if proc.poll() is None and isinstance(proc_pid, int) and not isinstance(proc_pid, bool) and proc_pid > 0:
                    stop_pid(proc_pid, proc=proc, timeout=5.0)
                _close_proc_streams(proc)
            self.proc = None
        if self._log_file is not None:
            with contextlib.suppress(OSError):
                self._log_file.close()
            self._log_file = None

    def __enter__(self) -> HelperGateway:
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def read_card_state(db_path: Path, card_id: str) -> dict[str, Any]:
    """Read a card's current row, latest run, and event kinds from ``kanban.db``."""
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        task = conn.execute("SELECT id, status, assignee, completed_at, current_run_id, last_failure_error FROM tasks WHERE id = ?", (card_id,)).fetchone()
        run = conn.execute(
            "SELECT id, status, outcome, summary, error, ended_at FROM task_runs WHERE task_id = ? ORDER BY id DESC LIMIT 1", (card_id,)
        ).fetchone()
        events = [row["kind"] for row in conn.execute("SELECT kind FROM task_events WHERE task_id = ? ORDER BY id ASC", (card_id,)).fetchall()]
        return {
            "task": dict(task) if task else None,
            "run": dict(run) if run else None,
            "events": events,
        }
    finally:
        conn.close()


def read_card_snapshot(db_path: Path, card_id: str) -> dict[str, Any]:
    """Read full claim/run/worker-PID state for one card so contracts can prove sibling cards stayed untouched."""
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        t_cols = _table_columns(conn, "tasks")
        r_cols = _table_columns(conn, "task_runs")
        claim_expr = "claim_lock" if "claim_lock" in t_cols else "NULL AS claim_lock"
        wpid_expr = "worker_pid" if "worker_pid" in t_cols else "NULL AS worker_pid"
        row = conn.execute(
            f"SELECT id, status, assignee, completed_at, current_run_id, {claim_expr}, {wpid_expr} FROM tasks WHERE id = ?",
            (card_id,),
        ).fetchone()
        run_count = int(conn.execute("SELECT COUNT(*) FROM task_runs WHERE task_id = ?", (card_id,)).fetchone()[0])
        active_run_count = int(conn.execute("SELECT COUNT(*) FROM task_runs WHERE task_id = ? AND ended_at IS NULL", (card_id,)).fetchone()[0])
        recorded_pids: set[int] = set()
        if row is not None and isinstance(row["worker_pid"], int) and row["worker_pid"] > 0:
            recorded_pids.add(int(row["worker_pid"]))
        if "worker_pid" in r_cols:
            for rrow in conn.execute("SELECT worker_pid FROM task_runs WHERE task_id = ? AND worker_pid IS NOT NULL", (card_id,)).fetchall():
                if isinstance(rrow["worker_pid"], int) and rrow["worker_pid"] > 0:
                    recorded_pids.add(int(rrow["worker_pid"]))
        return {
            "card_id": card_id,
            "status": row["status"] if row is not None else None,
            "assignee": row["assignee"] if row is not None else None,
            "claim_lock": row["claim_lock"] if row is not None else None,
            "worker_pid": row["worker_pid"] if row is not None else None,
            "current_run_id": row["current_run_id"] if row is not None else None,
            "completed_at": row["completed_at"] if row is not None else None,
            "run_count": run_count,
            "active_run_count": active_run_count,
            "live_worker_pids": sorted(p for p in recorded_pids if p != os.getpid() and pid_alive(p)),
        }
    finally:
        conn.close()


def _card_worker_pids(db_path: Path, card_id: str) -> set[int]:
    if not db_path.is_file():
        return set()
    conn = sqlite3.connect(db_path, timeout=10.0)
    try:
        t_cols = _table_columns(conn, "tasks")
        r_cols = _table_columns(conn, "task_runs")
        pids: set[int] = set()
        if "worker_pid" in t_cols:
            for (pid,) in conn.execute("SELECT worker_pid FROM tasks WHERE id = ? AND worker_pid IS NOT NULL", (card_id,)).fetchall():
                if isinstance(pid, int) and pid > 0:
                    pids.add(pid)
        if "worker_pid" in r_cols:
            for (pid,) in conn.execute("SELECT worker_pid FROM task_runs WHERE task_id = ? AND worker_pid IS NOT NULL", (card_id,)).fetchall():
                if isinstance(pid, int) and pid > 0:
                    pids.add(pid)
        return pids
    except sqlite3.Error:
        return set()
    finally:
        conn.close()


def _snapshot_live_worker_procs() -> dict[int, Any]:
    try:
        from hermes_cli import kanban_db_dispatch

        raw = getattr(kanban_db_dispatch, "_live_worker_procs", None)
        return dict(raw) if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _drop_live_worker_proc(pid: int) -> None:
    try:
        from hermes_cli import kanban_db_dispatch

        raw = getattr(kanban_db_dispatch, "_live_worker_procs", None)
        if isinstance(raw, dict):
            raw.pop(pid, None)
    except Exception:
        pass


def _reap_live_workers() -> list[int]:
    try:
        from hermes_cli import kanban_db_dispatch

        return list(kanban_db_dispatch.reap_worker_zombies() or [])
    except Exception:
        return []


def _read_worker_log_tail(card_id: str) -> str:
    try:
        from hermes_cli import kanban_db

        return (kanban_db.read_worker_log(card_id, tail_bytes=4000) or "").strip()
    except Exception:
        return ""


def _wait_for_card_terminal(db_path: Path, card_id: str, timeout: float = 120.0, poll_interval: float = 0.5) -> dict[str, Any]:
    deadline = time.monotonic() + max(timeout, 0.0)
    state = read_card_state(db_path, card_id)
    exited_at: float | None = None
    while time.monotonic() < deadline:
        reaped = _reap_live_workers()
        state = read_card_state(db_path, card_id)
        status = (state.get("task") or {}).get("status")
        if status in ("done", "blocked", "review"):
            return state
        if reaped and exited_at is None:
            exited_at = time.monotonic()
        # Give a reaped worker 2 s for any final SQLite commit before concluding it exited without completing.
        if exited_at is not None and time.monotonic() - exited_at >= 2.0:
            return state
        time.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))
    return state


def run_first_card_e2e(
    *,
    card_id: str,
    helper_id: str,
    helper_home: Path,
    hermes_root: Path,
    lock_dir: Path,
    log_path: Path,
    model: LoopbackCardModel,
    env: dict[str, str],
    python_exe: str | Path = sys.executable,
    gateway_cls: type[HelperGateway] = HelperGateway,
    dispatch_fn: Callable[[Path], Any] | None = None,
    fallback_runner: Callable[[str], tuple[bool, str]] | None = None,
    gateway_timeout: float = 90.0,
    card_timeout: float = 120.0,
    worker_exit_timeout: float = 20.0,
) -> dict[str, Any]:
    """Run *helper_id*'s first card end to end against *model*.

    1. Primary path (``mode="gateway"``): starts a scoped foreground ``--sessions-only`` gateway for
       *helper_home* (bypassing ``spawn_unmanaged_gateway``'s ``CREATE_BREAKAWAY_FROM_JOB`` refusal), runs
       Hermes's real ``kanban_db_dispatch.dispatch_once`` (spawning ``hermes_cli.kanban_worker_client`` ->
       ``gateway/session_kanban.py`` -> ``agent.managed_worker``), waits for the card to reach ``done`` AND
       for the spawned worker client to exit cleanly BEFORE stopping the gateway (otherwise a still-live
       ``kanban_worker_client`` loses its socket, retries ``ensure_gateway_runtime()``, and spawns a detached
       root multiplexer gateway whose embedded dispatcher claims the other helpers' cards).
    2. Test-only fallback (``mode="in_process_fallback"``): if the gateway path cannot start or hits
       ``windows_breakaway_unavailable`` / owner connection failure in a locked-down test host, invokes
       *fallback_runner* (which runs Hermes's real ``AIAgent`` + worker plugins + ``kanban_complete`` +
       goal-mode judge loop inside the helper's scope).
    """
    db_path = hermes_root / "kanban.db"
    started_pids: set[int] = set()
    worker_pids: set[int] = set()
    worker_procs: dict[int, Any] = {}

    def _default_dispatch(path: Path) -> Any:
        from hermes_cli import kanban_db_dispatch
        from hermes_cli.kanban_db_connect import connect

        def _tracked_spawn(task: Any, workspace: str, *, board: str | None = None) -> int | None:
            if getattr(task, "id", None) != card_id or getattr(task, "assignee", None) != helper_id:
                raise RuntimeError(f"refusing to spawn unexpected card {getattr(task, 'id', None)!r} for {getattr(task, 'assignee', None)!r}")
            pid = kanban_db_dispatch._default_spawn(task, workspace, board=board)
            if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
                worker_pids.add(pid)
                started_pids.add(pid)
            return pid

        conn = connect(path)
        try:
            return kanban_db_dispatch.dispatch_once(conn, spawn_fn=_tracked_spawn, max_spawn=1, board="default")
        finally:
            conn.close()

    def _record_new_workers(before_procs: Mapping[int, Any], res: Any = None) -> None:
        after_procs = _snapshot_live_worker_procs()
        for pid, proc in after_procs.items():
            if pid not in before_procs:
                worker_pids.add(pid)
                started_pids.add(pid)
                worker_procs[pid] = proc
        for pid in _card_worker_pids(db_path, card_id):
            worker_pids.add(pid)
            started_pids.add(pid)
        if res is not None:
            raw_procs = getattr(res, "worker_procs", None)
            if isinstance(raw_procs, Mapping):
                for pid, proc in raw_procs.items():
                    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
                        worker_pids.add(pid)
                        started_pids.add(pid)
                        worker_procs[pid] = proc
            raw_pids = getattr(res, "worker_pids", None)
            if isinstance(raw_pids, Iterable) and not isinstance(raw_pids, (str, bytes)):
                for pid in raw_pids:
                    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
                        worker_pids.add(pid)
                        started_pids.add(pid)

    def _stop_live_workers(before_procs: Mapping[int, Any], *, grace_timeout: float) -> None:
        _record_new_workers(before_procs)
        if not worker_pids:
            return
        # Give kanban_worker_client a bounded window to observe its terminal prompt.receipt and exit cleanly
        # while HelperGateway is still answering; force-stop any surviving worker BEFORE stopping the gateway.
        still_alive = wait_for_pids_exit(worker_pids, procs=worker_procs, timeout=grace_timeout) if grace_timeout > 0 else sorted(worker_pids)
        for pid in still_alive:
            stop_pid(pid, proc=worker_procs.get(pid), timeout=10.0)
            _drop_live_worker_proc(pid)
        for pid in list(worker_pids):
            if _proc_exited(pid, worker_procs.get(pid)):
                _drop_live_worker_proc(pid)

    def _cleanup_after_gateway() -> list[int]:
        for home in (helper_home, hermes_root):
            gw_pid = _read_gateway_pid(home)
            if gw_pid > 0 and gw_pid != os.getpid() and pid_alive(gw_pid):
                started_pids.add(gw_pid)
                stop_gateway_at_home(home, python_exe=python_exe, base_env=env, proc=worker_procs.get(gw_pid))
        for pid in sorted(started_pids):
            if not _proc_exited(pid, worker_procs.get(pid)):
                stop_pid(pid, proc=worker_procs.get(pid), timeout=10.0)
                _drop_live_worker_proc(pid)
        live = {p for p in started_pids if not _proc_exited(p, worker_procs.get(p))}
        live.update(live_sandbox_gateway_pids(helper_home, hermes_root))
        return sorted(live)

    dispatch = dispatch_fn or _default_dispatch
    fallback_reason = ""
    spawned = False
    gateway_outcome: dict[str, Any] | None = None
    before_procs = _snapshot_live_worker_procs()

    try:
        with gateway_cls(
            python_exe=python_exe,
            helper_home=helper_home,
            hermes_root=hermes_root,
            lock_dir=lock_dir,
            log_path=log_path,
            env=env,
        ) as gw:
            try:
                proc_obj = getattr(gw, "proc", None)
                proc_pid = getattr(proc_obj, "pid", None)
                if isinstance(proc_pid, int) and not isinstance(proc_pid, bool) and proc_pid > 0:
                    if proc_obj is None or proc_obj.poll() is None:
                        started_pids.add(proc_pid)
                    if proc_obj is not None:
                        worker_procs[proc_pid] = proc_obj
                ready, ready_detail = gw.wait_ready(timeout=gateway_timeout)
                gw_pid = _read_gateway_pid(helper_home)
                if gw_pid > 0:
                    started_pids.add(gw_pid)
                if not ready:
                    fallback_reason = f"helper gateway unavailable ({ready_detail[:300]})"
                else:
                    prev_kanban_home = os.environ.get("HERMES_KANBAN_HOME")
                    prev_lock_dir = os.environ.get("HERMES_GATEWAY_LOCK_DIR")
                    os.environ["HERMES_KANBAN_HOME"] = str(hermes_root)
                    os.environ["HERMES_GATEWAY_LOCK_DIR"] = str(lock_dir)
                    try:
                        res = dispatch(db_path)
                    finally:
                        if prev_kanban_home is None:
                            os.environ.pop("HERMES_KANBAN_HOME", None)
                        else:
                            os.environ["HERMES_KANBAN_HOME"] = prev_kanban_home
                        if prev_lock_dir is None:
                            os.environ.pop("HERMES_GATEWAY_LOCK_DIR", None)
                        else:
                            os.environ["HERMES_GATEWAY_LOCK_DIR"] = prev_lock_dir
                    _record_new_workers(before_procs, res)

                    spawned = any(item[0] == card_id and item[1] == helper_id for item in (getattr(res, "spawned", None) or []))
                    if not spawned:
                        fallback_reason = f"dispatch_once did not spawn {card_id} (auto_blocked={getattr(res, 'auto_blocked', [])})"
                    else:
                        state = _wait_for_card_terminal(db_path, card_id, timeout=card_timeout)
                        _record_new_workers(before_procs)
                        status = (state.get("task") or {}).get("status") or ""
                        if status == "done" and model.worker_calls >= 1 and model.complete_tool_calls >= 1:
                            gateway_outcome = {
                                "ok": True,
                                "mode": "gateway",
                                "card_id": card_id,
                                "status": status,
                                "spawned": True,
                                "worker_calls": model.worker_calls,
                                "complete_tool_calls": model.complete_tool_calls,
                                "judge_calls": model.judge_calls,
                                "fallback_reason": "",
                                "detail": "completed via helper gateway + kanban_worker_client + managed_worker",
                            }
                        else:
                            worker_log = _read_worker_log_tail(card_id)
                            gw_tail = _read_tail(log_path, 600)
                            if (
                                BREAKAWAY_MARKER in worker_log
                                or BREAKAWAY_MARKER in gw_tail
                                or "Gateway inaccessible" in worker_log
                                or "Gateway connection failed" in worker_log
                            ):
                                fallback_reason = f"worker client hit gateway/breakaway error: {worker_log[-300:] or gw_tail[-300:]}"
                            else:
                                gateway_outcome = {
                                    "ok": False,
                                    "mode": "gateway",
                                    "card_id": card_id,
                                    "status": status,
                                    "spawned": True,
                                    "worker_calls": model.worker_calls,
                                    "complete_tool_calls": model.complete_tool_calls,
                                    "judge_calls": model.judge_calls,
                                    "fallback_reason": "",
                                    "detail": f"card ended with status={status!r}, worker_calls={model.worker_calls}; worker_log={worker_log[-500:]}; gw={gw_tail[-400:]}",
                                }
            finally:
                # CRITICAL: wait for / stop every spawned worker client BEFORE exiting `with gw:` stops HelperGateway.
                grace = worker_exit_timeout if gateway_outcome and gateway_outcome.get("ok") else min(worker_exit_timeout, 2.0)
                _stop_live_workers(before_procs, grace_timeout=grace)
                started_pids.update(getattr(gw, "started_pids", set()))
    finally:
        surviving_pids = _cleanup_after_gateway()

    if gateway_outcome is not None:
        return {
            **gateway_outcome,
            "mode_label": first_card_mode_label(gateway_outcome.get("mode")),
            "started_pids": sorted(started_pids),
            "surviving_pids": surviving_pids,
        }

    # Documented TEST-ONLY in-process fallback (never used in production).
    if fallback_runner is None:
        state = read_card_state(db_path, card_id)
        return {
            "ok": False,
            "mode": "gateway",
            "mode_label": first_card_mode_label("gateway"),
            "card_id": card_id,
            "status": (state.get("task") or {}).get("status") or "",
            "spawned": spawned,
            "worker_calls": model.worker_calls,
            "complete_tool_calls": model.complete_tool_calls,
            "judge_calls": model.judge_calls,
            "fallback_reason": fallback_reason,
            "detail": fallback_reason,
            "started_pids": sorted(started_pids),
            "surviving_pids": surviving_pids,
        }

    fb_ok, fb_detail = fallback_runner(fallback_reason)
    surviving_pids = _cleanup_after_gateway()
    state = read_card_state(db_path, card_id)
    status = (state.get("task") or {}).get("status") or ""
    ok = bool(fb_ok) and status == "done" and model.worker_calls >= 1 and model.complete_tool_calls >= 1
    return {
        "ok": ok,
        "mode": "in_process_fallback",
        "mode_label": first_card_mode_label("in_process_fallback"),
        "card_id": card_id,
        "status": status,
        "spawned": spawned,
        "worker_calls": model.worker_calls,
        "complete_tool_calls": model.complete_tool_calls,
        "judge_calls": model.judge_calls,
        "fallback_reason": fallback_reason,
        "detail": fb_detail,
        "started_pids": sorted(started_pids),
        "surviving_pids": surviving_pids,
    }


def check_second_card_dispatchable(
    db_path: Path,
    *,
    helper_id: str,
    chief_home: Path,
    helper_home: Path,
    hermes_root: Path,
    dispatch_probe: Callable[[Path, str], tuple[bool, str]] | None = None,
) -> dict[str, Any]:
    """Prove Chief's embedded kanban dispatcher can pick up a SECOND ready card for *helper_id*.

    Verifies Chief's gateway config keeps ``kanban.dispatch_in_gateway`` on (default True) without excluding
    *helper_id*, verifies *helper_home*'s ``config.yaml`` does NOT persist ``gateway.standalone: true`` or
    ``kanban.dispatch_in_gateway: false``, and runs a dry-run ``dispatch_once`` probe on a temporary second
    ``ready`` card (cleaned up in ``finally`` so the board stays untouched).
    """
    import yaml

    chief_cfg = yaml.safe_load((chief_home / "config.yaml").read_text(encoding="utf-8")) or {}
    helper_cfg = yaml.safe_load((helper_home / "config.yaml").read_text(encoding="utf-8")) or {}
    chief_kanban = chief_cfg.get("kanban") if isinstance(chief_cfg.get("kanban"), dict) else {}
    helper_gw = helper_cfg.get("gateway") if isinstance(helper_cfg.get("gateway"), dict) else {}
    helper_kanban = helper_cfg.get("kanban") if isinstance(helper_cfg.get("kanban"), dict) else {}

    chief_dispatch_enabled = chief_kanban.get("dispatch_in_gateway", True) is not False
    if "dispatch_profiles" in chief_kanban:
        raw_profiles = chief_kanban["dispatch_profiles"]
        if isinstance(raw_profiles, (list, tuple)):
            allowed = {str(p).strip().lower() for p in raw_profiles if str(p).strip()}
        elif isinstance(raw_profiles, str):
            allowed = {p.strip().lower() for p in raw_profiles.split(",") if p.strip()}
        else:
            allowed = set()
        chief_allows_helper = helper_id.strip().lower() in allowed
    else:
        chief_allows_helper = True

    helper_non_standalone = helper_gw.get("standalone") is not True
    helper_dispatch_default = helper_kanban.get("dispatch_in_gateway") is not False

    if dispatch_probe is not None:
        picked_up, detail = dispatch_probe(db_path, helper_id)
    else:
        from hermes_cli import kanban_db, kanban_db_dispatch
        from hermes_cli.kanban_db_connect import connect

        prev_kanban_home = os.environ.get("HERMES_KANBAN_HOME")
        os.environ["HERMES_KANBAN_HOME"] = str(hermes_root)
        conn = connect(db_path)
        second_id = ""
        try:
            second_id = str(
                kanban_db.create_task(
                    conn,
                    title=f"Second job probe: {helper_id}",
                    body="Verify Chief's gateway dispatcher picks up a helper's second card after its first card finishes.",
                    assignee=helper_id,
                    created_by="chief",
                    workspace_kind="dir",
                    workspace_path=str(helper_home),
                    priority=100,
                )
            )
            res = kanban_db_dispatch.dispatch_once(conn, dry_run=True, board="default")
            spawned_match = any(item[0] == second_id and item[1] == helper_id for item in (getattr(res, "spawned", None) or []))
            skipped = second_id in (getattr(res, "skipped_nonspawnable", None) or [])
            guarded = any(item[0] == second_id for item in (getattr(res, "respawn_guarded", None) or []))
            picked_up = spawned_match and not skipped and not guarded
            detail = (
                f"second_id={second_id} spawned={getattr(res, 'spawned', [])} "
                f"skipped_nonspawnable={getattr(res, 'skipped_nonspawnable', [])} "
                f"respawn_guarded={getattr(res, 'respawn_guarded', [])}"
            )
        finally:
            if second_id:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("DELETE FROM task_events WHERE task_id = ?", (second_id,))
                    conn.execute("DELETE FROM task_runs WHERE task_id = ?", (second_id,))
                    conn.execute("DELETE FROM kanban_notify_subs WHERE task_id = ?", (second_id,))
                    conn.execute("DELETE FROM tasks WHERE id = ?", (second_id,))
                    conn.commit()
            conn.close()
            if prev_kanban_home is None:
                os.environ.pop("HERMES_KANBAN_HOME", None)
            else:
                os.environ["HERMES_KANBAN_HOME"] = prev_kanban_home

    return {
        "ok": bool(chief_dispatch_enabled and chief_allows_helper and helper_non_standalone and helper_dispatch_default and picked_up),
        "chiefDispatchEnabled": chief_dispatch_enabled,
        "chiefAllowsHelper": chief_allows_helper,
        "helperNonStandalone": helper_non_standalone,
        "helperDispatchDefault": helper_dispatch_default,
        "secondCardPickedUp": picked_up,
        "detail": detail,
    }


def run_card_in_process_worker(*, card_id: str, helper_id: str, helper_home: Path, hermes_root: Path, model_url: str) -> dict[str, Any]:
    """TEST-ONLY in-process kanban worker fallback (called inside a helper-scoped subprocess).

    Executes Hermes's real plugin discovery (``vault_guard``, ``mail_guard``, ``routines``, ``skill_events``),
    built-in tools, preloaded role skill prompt, ``AIAgent.run_conversation()``, ``kanban_complete`` tool,
    goal-mode judge gate, and ``run_kanban_goal_loop()`` against the local loopback fake model — without
    requiring Windows job-object breakaway or a detached gateway daemon.
    """
    from agent.skill_commands import build_preloaded_skills_prompt
    from hermes_cli import kanban_db
    from hermes_cli.config import load_config
    from hermes_cli.goals import DEFAULT_MAX_TURNS, run_kanban_goal_loop
    from hermes_cli.kanban_db_connect import connect
    from hermes_cli.plugins import discover_plugins
    from run_agent import AIAgent
    from tools.registry import discover_builtin_tools
    from tools.toolsets import _get_platform_tools

    db_path = hermes_root / "kanban.db"
    conn = connect(db_path)
    try:
        task = kanban_db.get_task(conn, card_id)
        if task is None:
            raise RuntimeError(f"kanban task {card_id} not found")
        if task.status in ("running", "blocked"):
            # Reset only a failed pre-fallback attempt (e.g. windows_breakaway_unavailable) back to ready.
            with kanban_db.write_txn(conn):
                conn.execute(
                    "UPDATE tasks SET status = 'ready', claim_lock = NULL, claim_expires = NULL, "
                    "worker_pid = NULL, worker_started_at = NULL, consecutive_failures = 0 WHERE id = ?",
                    (card_id,),
                )
        claimed = kanban_db.claim_task(conn, card_id, claimer=helper_id, expect_assignee=helper_id)
        if claimed is None:
            raise RuntimeError(f"could not claim kanban task {card_id} for {helper_id}")
        context = kanban_db.build_worker_context(conn, card_id)
        run_id = claimed.current_run_id
        claim_lock = claimed.claim_lock or ""
        workspace = claimed.workspace_path or str(helper_home)
        skills = list(claimed.skills or ())
        goal_mode = bool(claimed.goal_mode)
        goal_text = "\n\n".join(p for p in (claimed.title or "", claimed.body or "") if p)
        goal_max_turns = claimed.goal_max_turns or DEFAULT_MAX_TURNS
    finally:
        conn.close()

    worker_env = {
        "HERMES_KANBAN_TASK": card_id,
        "HERMES_KANBAN_BOARD": "default",
        "HERMES_KANBAN_DB": str(db_path),
        "HERMES_KANBAN_HOME": str(hermes_root),
        "HERMES_KANBAN_WORKSPACES_ROOT": str(hermes_root / "kanban" / "workspaces"),
        "HERMES_KANBAN_RUN_ID": str(run_id),
        "HERMES_KANBAN_CLAIM_LOCK": claim_lock,
        "HERMES_KANBAN_WORKSPACE": workspace,
        "HERMES_PROFILE": helper_id,
        "HERMES_SESSION_SOURCE": "kanban",
        **({"HERMES_KANBAN_GOAL_MODE": "1"} if goal_mode else {}),
    }
    saved_env = {k: os.environ.get(k) for k in worker_env}
    saved_cwd = os.getcwd()
    os.environ.update(worker_env)
    try:
        if os.path.isdir(workspace):
            os.chdir(workspace)
        discover_plugins()
        discover_builtin_tools()
        cfg = load_config() or {}
        toolsets = sorted(_get_platform_tools(cfg, "cli") | {"kanban"})
        disabled = list((cfg.get("agent") or {}).get("disabled_toolsets") or [])
        skills_prompt, _loaded, _missing = build_preloaded_skills_prompt(skills, task_id=card_id)
        prompt = "\n\n".join(part for part in (skills_prompt, context, f"work kanban task {card_id}") if part)

        agent = AIAgent(
            base_url=model_url,
            api_key="compat-test-local-key",
            provider="custom",
            model=MODEL_ID,
            max_iterations=8,
            enabled_toolsets=toolsets,
            disabled_toolsets=disabled,
            platform="kanban",
            skip_background_review=True,
            quiet_mode=True,
        )
        try:
            result = agent.run_conversation(prompt)
            final_text = result.get("final_response", "") if isinstance(result, dict) else str(result or "")
            goal_outcome: dict[str, Any] = {}
            if goal_mode:

                def _status() -> str | None:
                    c = connect(db_path)
                    try:
                        return kanban_db.goal_run_status(c, card_id, run_id)
                    finally:
                        c.close()

                def _block(reason: str) -> None:
                    c = connect(db_path)
                    try:
                        kanban_db.block_task(c, card_id, reason=reason, expected_run_id=run_id)
                    finally:
                        c.close()

                def _turn(nudge: str) -> str:
                    res = agent.run_conversation(nudge)
                    return res.get("final_response", "") if isinstance(res, dict) else str(res or "")

                goal_outcome = run_kanban_goal_loop(
                    task_id=card_id,
                    goal_text=goal_text,
                    run_turn=_turn,
                    task_status_fn=_status,
                    block_fn=_block,
                    max_turns=goal_max_turns,
                    first_response=final_text,
                )
            return {"ok": True, "final_response": final_text, "goal_outcome": goal_outcome}
        finally:
            if hasattr(agent, "release_clients"):
                with contextlib.suppress(Exception):
                    agent.release_clients()
    finally:
        with contextlib.suppress(OSError):
            os.chdir(saved_cwd)
        for key, prev in saved_env.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
