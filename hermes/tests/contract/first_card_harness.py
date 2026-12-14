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
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

MODEL_ID = "tiny-local"
HANDOFF_SUMMARY = "Done: sources attached; both acceptance checks pass."
BREAKAWAY_MARKER = "windows_breakaway_unavailable"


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

    def handle_error(self, request: Any, client_address: Any) -> None:
        if isinstance(sys.exc_info()[1], (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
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
                req = json.loads(raw or b"{}")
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
        self._thread = threading.Thread(target=self._server.serve_forever, name="compat-loopback-card-model", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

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
        self._log_file = open(self.log_path, "w", encoding="utf-8")
        kwargs: dict[str, Any] = {
            "env": self.gateway_env(),
            "cwd": str(self.helper_home),
            "stdin": subprocess.DEVNULL,
            "stdout": self._log_file,
            "stderr": subprocess.STDOUT,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = self._popen_fn(self.command(), **kwargs)
        return self

    def _discover(self) -> Any:
        if self._discover_fn is not None:
            return self._discover_fn(self.helper_home)
        from hermes_cli.gateway_runtime import discover_gateway_endpoint

        return discover_gateway_endpoint(self.helper_home, timeout=2.0)

    def wait_ready(self, timeout: float = 90.0, poll_interval: float = 0.5) -> tuple[bool, str]:
        deadline = time.monotonic() + timeout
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
            time.sleep(poll_interval)
        tail = _read_tail(self.log_path)
        return False, f"helper gateway not ready within {timeout:.0f}s (last={last_state}): {tail}"

    def stop(self) -> None:
        if self.proc is not None:
            try:
                if self.proc.poll() is None:
                    pid = _read_gateway_pid(self.helper_home)
                    if pid:
                        marker = (
                            "import sys\n"
                            "from gateway.status import write_planned_stop_marker\n"
                            "sys.exit(0 if write_planned_stop_marker(int(sys.argv[1])) else 1)"
                        )
                        for _ in (1, 2):
                            if self.proc.poll() is not None:
                                break
                            subprocess.run(
                                [self.python_exe, "-B", "-c", marker, str(pid)],
                                env={**self.base_env, "HERMES_HOME": str(self.helper_home)},
                                capture_output=True,
                                timeout=20,
                            )
                            try:
                                self.proc.wait(timeout=15)
                                break
                            except subprocess.TimeoutExpired:
                                continue
                    if self.proc.poll() is None:
                        if os.name == "nt":
                            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True, timeout=15)
                        else:
                            self.proc.terminate()
                        with contextlib.suppress(subprocess.TimeoutExpired):
                            self.proc.wait(timeout=10)
            finally:
                self.proc = None
        if self._log_file is not None:
            with contextlib.suppress(OSError):
                self._log_file.close()
            self._log_file = None

    def __enter__(self) -> HelperGateway:
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()


def read_card_state(db_path: Path, card_id: str) -> dict[str, Any]:
    """Read a card's current row, latest run, and event kinds from ``kanban.db``."""
    conn = sqlite3.connect(db_path)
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
    deadline = time.monotonic() + timeout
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
        time.sleep(poll_interval)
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
) -> dict[str, Any]:
    """Run *helper_id*'s first card end to end against *model*.

    1. Primary path (``mode="gateway"``): starts a scoped foreground ``--sessions-only`` gateway for
       *helper_home* (bypassing ``spawn_unmanaged_gateway``'s ``CREATE_BREAKAWAY_FROM_JOB`` refusal), runs
       Hermes's real ``kanban_db_dispatch.dispatch_once`` (spawning ``hermes_cli.kanban_worker_client`` ->
       ``gateway/session_kanban.py`` -> ``agent.managed_worker``), and waits for the card to reach ``done``.
    2. Test-only fallback (``mode="in_process_fallback"``): if the gateway path cannot start or hits
       ``windows_breakaway_unavailable`` / owner connection failure in a locked-down test host, invokes
       *fallback_runner* (which runs Hermes's real ``AIAgent`` + worker plugins + ``kanban_complete`` +
       goal-mode judge loop inside the helper's scope).
    """
    db_path = hermes_root / "kanban.db"

    def _default_dispatch(path: Path) -> Any:
        from hermes_cli import kanban_db_dispatch
        from hermes_cli.kanban_db_connect import connect

        conn = connect(path)
        try:
            return kanban_db_dispatch.dispatch_once(conn, max_spawn=1, board="default")
        finally:
            conn.close()

    dispatch = dispatch_fn or _default_dispatch
    fallback_reason = ""
    spawned = False

    with gateway_cls(
        python_exe=python_exe,
        helper_home=helper_home,
        hermes_root=hermes_root,
        lock_dir=lock_dir,
        log_path=log_path,
        env=env,
    ) as gw:
        ready, ready_detail = gw.wait_ready(timeout=gateway_timeout)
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

            spawned = any(item[0] == card_id and item[1] == helper_id for item in (getattr(res, "spawned", None) or []))
            if not spawned:
                fallback_reason = f"dispatch_once did not spawn {card_id} (auto_blocked={getattr(res, 'auto_blocked', [])})"
            else:
                state = _wait_for_card_terminal(db_path, card_id, timeout=card_timeout)
                status = (state.get("task") or {}).get("status") or ""
                if status == "done" and model.worker_calls >= 1 and model.complete_tool_calls >= 1:
                    return {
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
                    return {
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

    # Documented TEST-ONLY in-process fallback (never used in production).
    if fallback_runner is None:
        state = read_card_state(db_path, card_id)
        return {
            "ok": False,
            "mode": "gateway",
            "card_id": card_id,
            "status": (state.get("task") or {}).get("status") or "",
            "spawned": spawned,
            "worker_calls": model.worker_calls,
            "complete_tool_calls": model.complete_tool_calls,
            "judge_calls": model.judge_calls,
            "fallback_reason": fallback_reason,
            "detail": fallback_reason,
        }

    fb_ok, fb_detail = fallback_runner(fallback_reason)
    state = read_card_state(db_path, card_id)
    status = (state.get("task") or {}).get("status") or ""
    ok = bool(fb_ok) and status == "done" and model.worker_calls >= 1 and model.complete_tool_calls >= 1
    return {
        "ok": ok,
        "mode": "in_process_fallback",
        "card_id": card_id,
        "status": status,
        "spawned": spawned,
        "worker_calls": model.worker_calls,
        "complete_tool_calls": model.complete_tool_calls,
        "judge_calls": model.judge_calls,
        "fallback_reason": fallback_reason,
        "detail": fb_detail,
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
