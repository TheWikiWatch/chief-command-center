"""Compatibility suite for a built Hermes payload (PLAN §8 "Upstream tracking").

    python packaging/upstream/compat.py --payload <dir> [--work <dir>] [--network] [--report <file.md>] [--only <name>]

Runs, against that payload's own Python and launcher, on throwaway homes only:

1. Plugin import: every bridge module imports; imports of Hermes's private (underscore) names are listed.
2. The contract runners: providers, persona, looks, fleet, the mint end-to-end check (a fresh install minting one
   helper per role type), Fleet Health, routines, Second Brain, tools, speech model (offline unless --network).
3. The bridge's unit tests under the payload interpreter.
4. Gateway smoke: provision a fresh profile the way the app does, start `hermes -p chief gateway run` on a
   free port with its own lock folder, check /health, /snapshot, /transcript, /setup/status, /voice/model and
   /persona, then stop only that gateway with Hermes's planned-stop marker (never `hermes gateway stop`, which
   on Windows can stop other installs' gateways on the same PC).
5. With --network: Edge TTS speaks without a key (inside the speech-model contract).

Exit 0 when everything passed. The Markdown report is what the candidate PR or blocked-upgrade issue shows.
"""

from __future__ import annotations

import argparse
import ast
import ctypes
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "hermes" / "plugins" / "chief-dashboard-bridge"

# Windows Job Object + process-creation flags for breakaway-capable contract runs.
# Hermes 1.0.3's detached daemon launcher (`hermes_cli/gateway_runtime_start.py`) passes CREATE_BREAKAWAY_FROM_JOB
# and raises `windows_breakaway_unavailable` when an enclosing Job Object lacks BREAKAWAY_OK.
JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x00000800
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000
BREAKAWAY_ENV = "COMPAT_WINDOWS_BREAKAWAY_AVAILABLE"


class Payload:
    def __init__(self, root: Path):
        self.root = root
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["runtime"]
        self.python = root / manifest["storePython"]
        self.site = root / manifest["sitePackages"]
        self.repo = root / manifest["repoDir"]
        self.launcher = root / manifest["commands"]["hermes"]

    def env(self, **extra: str) -> dict[str, str]:
        keep = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "SYSTEMROOT",
                "WINDIR",
                "TEMP",
                "TMP",
                "PATH",
                "PATHEXT",
                "COMSPEC",
                "USERPROFILE",
                "LOCALAPPDATA",
                "APPDATA",
                "HOMEDRIVE",
                "HOMEPATH",
                "USERNAME",
            }
        }
        keep.update({"PYTHONPATH": os.pathsep.join([str(self.site), str(self.repo)]), "PYTHONIOENCODING": "utf-8"})
        keep.update(extra)
        return keep


def windows_breakaway_available(python_exe: str | Path | None = None) -> tuple[bool, str]:
    """Probe whether this host allows ``CREATE_BREAKAWAY_FROM_JOB`` (Windows only).

    Mirrors ``hermes_cli/gateway_runtime_start.py``: only ``CreateProcess``'s own verdict proves whether the
    enclosing Windows Job Object allows breakaway. On non-Windows hosts this always returns ``(True, "posix")``.
    """
    if os.name != "nt":
        return True, "posix"
    exe = str(python_exe or sys.executable)
    try:
        probe = subprocess.run(
            [exe, "-B", "-c", "pass"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=CREATE_BREAKAWAY_FROM_JOB | CREATE_NO_WINDOW,
        )
    except OSError as exc:
        winerror = getattr(exc, "winerror", None)
        detail = f"WinError {winerror}: {exc.strerror}" if winerror is not None else str(exc)
        return False, detail
    except subprocess.TimeoutExpired:
        return False, "probe timed out"
    if probe.returncode == 0:
        return True, "ok"
    return False, f"probe exited {probe.returncode}"


def create_breakaway_job() -> int:
    """Create an unnamed Windows Job Object with ``KILL_ON_JOB_CLOSE | BREAKAWAY_OK``.

    Closing the returned handle ends every non-breakaway process left in the job, while children that explicitly
    request ``CREATE_BREAKAWAY_FROM_JOB`` (such as Hermes's detached gateway start) may break away cleanly.
    """
    if os.name != "nt":
        raise OSError("Windows Job Objects are only available on Windows")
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
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = _ExtendedLimit()
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK
    if not kernel32.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS, ctypes.byref(limits), ctypes.sizeof(limits)):
        error = ctypes.get_last_error()
        kernel32.CloseHandle(job)
        raise ctypes.WinError(error)
    return int(job)


def _close_win_handle(handle: int) -> None:
    if os.name != "nt" or not handle:
        return
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle(handle)


def _assign_and_resume(job: int, proc: subprocess.Popen) -> None:
    """Assign a ``CREATE_SUSPENDED`` Windows child to *job* and resume it."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    handle = int(proc._handle)  # type: ignore[attr-defined]
    if not kernel32.AssignProcessToJobObject(job, handle):
        error = ctypes.get_last_error()
        proc.kill()
        raise ctypes.WinError(error)
    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
    ntdll.NtResumeProcess.restype = ctypes.c_long
    if ntdll.NtResumeProcess(handle) != 0:
        proc.kill()
        raise OSError(f"could not resume child {proc.pid}")


def _format_output(returncode: int, stdout: str, stderr: str) -> tuple[bool, str]:
    # The check's own lines (ok / FAIL) are on stdout; stderr is for tracebacks, and a test server's can be long. So
    # stdout is kept whole (up to a limit) and stderr only as a short tail after it, never crowding stdout out.
    out, err = stdout.strip(), stderr.strip()
    return returncode == 0, out[-12000:] + (f"\n--- stderr, last lines ---\n{err[-1500:]}" if err else "")


def _run_in_breakaway_job(cmd: list[str], env: dict[str, str], timeout: int, cwd: Path | None) -> tuple[bool, str]:
    job = create_breakaway_job()
    try:
        proc = subprocess.Popen(
            cmd,
            env=env,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_SUSPENDED | CREATE_BREAKAWAY_FROM_JOB | CREATE_NO_WINDOW,
        )
        try:
            _assign_and_resume(job, proc)
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return False, f"timed out after {timeout}s"
        return _format_output(proc.returncode or 0, out, err)
    finally:
        _close_win_handle(job)


def run(cmd: list[str], env: dict[str, str], timeout: int = 900, cwd: Path | None = None, *, allow_breakaway_job: bool = False) -> tuple[bool, str]:
    child_env = env
    if allow_breakaway_job:
        breakaway_ok, _reason = windows_breakaway_available(cmd[0] if cmd else None)
        child_env = {**env, BREAKAWAY_ENV: "1" if breakaway_ok else "0"}
        if os.name == "nt" and breakaway_ok:
            try:
                return _run_in_breakaway_job(cmd, child_env, timeout, cwd)
            except OSError:
                # If job creation/assignment was refused mid-flight, fall back to a plain subprocess and tell the
                # contract breakaway is unavailable so its test-only non-breakaway / in-process fallback handles it.
                child_env = {**env, BREAKAWAY_ENV: "0"}
    try:
        proc = subprocess.run(cmd, env=child_env, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"
    return _format_output(proc.returncode, proc.stdout, proc.stderr)


def private_imports() -> list[str]:
    found = []
    for path in sorted(PLUGIN.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and not node.module.startswith(".") and node.level == 0:
                for alias in node.names:
                    if alias.name.startswith("_") and node.module.split(".")[0] in {
                        "hermes_cli",
                        "agent",
                        "tools",
                        "gateway",
                        "hermes_constants",
                        "cli",
                        "utils",
                    }:
                        found.append(f"{path.name}: from {node.module} import {alias.name}")
    return found


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url: str, token: str, timeout: float = 5) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def gateway_smoke(p: Payload, work: Path) -> tuple[bool, str]:
    root = work / "gateway-home"
    profile = root / "profiles" / "chief"
    profile.mkdir(parents=True, exist_ok=True)
    port = free_port()
    token = secrets.token_urlsafe(32)
    ok, out = run(
        [
            str(p.python),
            "-B",
            str(REPO / "apps" / "desktop" / "python" / "provision.py"),
            "--plugins-src",
            str(REPO / "hermes" / "plugins"),
            "--bridge-port",
            str(port),
        ],
        p.env(HERMES_HOME=str(profile)),
    )
    if not ok:
        return False, f"provision failed: {out}"
    env = p.env(
        HERMES_HOME=str(root),
        HERMES_GATEWAY_LOCK_DIR=str(work / "locks"),
        CHIEF_DASHBOARD_TOKEN=token,
        CHIEF_DASHBOARD_PORT=str(port),
        HERMES_BIN=str(p.launcher),
    )
    log = open(work / "gateway-smoke.log", "w", encoding="utf-8")
    proc = subprocess.Popen([str(p.launcher), "-p", "chief", "gateway", "run"], env=env, cwd=profile, stdout=log, stderr=subprocess.STDOUT)
    lines = []
    try:
        deadline = time.time() + 120
        health = None
        while time.time() < deadline:
            if proc.poll() is not None:
                return False, f"gateway exited early ({proc.returncode}); see gateway-smoke.log"
            try:
                health = get(f"http://127.0.0.1:{port}/health", token)
                if health.get("ok") and health.get("profile") == "chief":
                    break
            except Exception:
                pass
            time.sleep(1)
        else:
            return False, "no healthy /health within 120 s"
        lines.append(f"/health {health}")
        for path in ("/snapshot", "/transcript?after=0", "/setup/status", "/voice/model", "/persona", "/setup/second-brain"):
            body = get(f"http://127.0.0.1:{port}{path}", token, timeout=30)
            if not body.get("ok", True) and path != "/setup/status":
                return False, f"{path} answered {str(body)[:300]}"
            lines.append(f"{path} ok")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5)
            return False, "/health answered without the token"
        except urllib.error.HTTPError as exc:
            if exc.code != 401:
                return False, f"/health without a token gave {exc.code}"
        lines.append("/health without token -> 401")
    finally:
        # Never `hermes gateway stop`: on Windows it can stop OTHER installs' gateways on this PC (it ends the
        # per-user task named after the profile and sweeps processes regardless of HERMES_HOME). Ask only this
        # gateway, in this home, to drain, with Hermes's own planned-stop marker.
        # The pid file appears a few seconds after /health answers.
        pid = 0
        for _ in range(60):
            try:
                pid = int(json.loads((profile / "gateway.pid").read_text(encoding="utf-8")).get("pid") or 0)
            except (OSError, ValueError):
                pid = 0
            if pid or proc.poll() is not None:
                break
            time.sleep(1)
        marker = "import sys\nfrom gateway.status import write_planned_stop_marker\nsys.exit(0 if write_planned_stop_marker(int(sys.argv[1])) else 1)"
        for attempt in (1, 2):  # the gateway's marker watcher may not be running yet on the first try
            if not pid or proc.poll() is not None:
                break
            marked, out = run([str(p.python), "-B", "-c", marker, str(pid)], p.env(HERMES_HOME=str(profile)), timeout=30)
            lines.append(f"planned-stop marker {attempt} for pid {pid}: {'written' if marked else 'FAILED ' + out[-300:]}")
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                continue
        try:
            proc.wait(timeout=5)
            lines.append(f"stopped cleanly (exit {proc.returncode})")
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            lines.append("did not stop within 40 s; ended its own process tree")
        log.close()
    return proc.returncode == 0 or "stopped cleanly" in lines[-1], "\n".join(lines)


def drop_user_path_under(folder: Path) -> int:
    """Take the suite's throwaway Hermes homes back off the Windows user PATH (Hermes adds each home's bin folder when
    it sets up its commands; scripts/user-path.mjs does the same for the smoke test). Returns how many went."""
    if os.name != "nt":
        return 0
    try:
        import winreg

        under = str(folder.resolve()).rstrip("\\").lower() + "\\"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            raw, kind = winreg.QueryValueEx(key, "Path")
            parts = [p for p in str(raw).split(";") if p]
            keep = [p for p in parts if not (os.path.expandvars(p).rstrip("\\").lower() + "\\").startswith(under)]
            if len(keep) != len(parts):
                winreg.SetValueEx(key, "Path", 0, kind, ";".join(keep))
            return len(parts) - len(keep)
    except OSError:
        return 0


def main() -> int:
    # A Windows runner's console is cp1252: the report can hold characters it can't print (box drawing, arrows).
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", required=True)
    parser.add_argument("--work", default="")
    parser.add_argument("--network", action="store_true")
    parser.add_argument("--report", default="")
    parser.add_argument("--only", default="", help="run only the checks whose name contains this text (the release runs the mint end-to-end check)")
    args = parser.parse_args()
    p = Payload(Path(args.payload).resolve())
    work = Path(args.work).resolve() if args.work else Path(tempfile.mkdtemp(prefix="chief-compat-"))
    work.mkdir(parents=True, exist_ok=True)
    results: list[tuple[str, bool, float, str]] = []

    def check(name: str, fn, retries: int = 0) -> None:
        if args.only and args.only not in name:
            return
        started = time.time()
        attempts: list[str] = []
        ok, detail = False, ""
        for _ in range(retries + 1):
            try:
                ok, detail = fn()
            except Exception as exc:  # a crash in the suite is a failed check, with its message
                ok, detail = False, f"{type(exc).__name__}: {exc}"
            if ok:
                break
            attempts.append(detail)
        if ok and attempts:  # passed on a retry: say so, so a flaky check stays visible
            detail = f"passed on attempt {len(attempts) + 1}; the first failure was:\n{attempts[0][-2000:]}\n---\n{detail}"
        results.append((name, ok, time.time() - started, detail))
        print(f"{'PASS' if ok else 'FAIL'} {name} ({time.time() - started:.0f}s)", flush=True)

    probe = (
        "import importlib.util, sys, types, pathlib; p = pathlib.Path(sys.argv[1]); pkg = types.ModuleType('bridge'); "
        "pkg.__path__ = [str(p)]; sys.modules['bridge'] = pkg\n"
        "for f in sorted(p.glob('*.py')):\n"
        "    name = 'bridge.' + ('__init__' if f.stem == '__init__' else f.stem)\n"
        "    if f.stem == '__init__': continue\n"
        "    spec = importlib.util.spec_from_file_location(name, f); m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)\n"
        "print('imported', len(list(p.glob('*.py'))) - 1, 'modules')"
    )
    # The app always runs the bridge in a provisioned profile. Since 1.0 Hermes refuses a named profile home that
    # doesn't exist (importing `cli` raises), so the import probes get an empty one.
    (work / "import-home" / "profiles" / "chief").mkdir(parents=True, exist_ok=True)
    check("plugin imports", lambda: run([str(p.python), "-B", "-c", probe, str(PLUGIN)], p.env(HERMES_HOME=str(work / "import-home" / "profiles" / "chief"))))
    # Every Hermes name the bridge relies on (hermes_api.CAPABILITIES) still exists in this Hermes.
    capability = (
        "import importlib.util, json, sys; spec = importlib.util.spec_from_file_location('hermes_api', sys.argv[1]); "
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); r = m.run_check(); "
        "print(json.dumps(r['missing']) if r['missing'] else 'all %d features present' % len(r['features'])); sys.exit(0 if r['ok'] else 1)"
    )
    check(
        "Hermes names the bridge uses",
        lambda: run(
            [str(p.python), "-B", "-c", capability, str(PLUGIN / "hermes_api.py")], p.env(HERMES_HOME=str(work / "import-home" / "profiles" / "chief"))
        ),
    )
    private = private_imports()
    results.append(("private Hermes names used (review)", True, 0.0, "\n".join(private) or "none"))

    def contract(script: str, *extra: str, network: bool = False, breakaway_job: bool = False):
        home = work / f"home-{script}" / "profiles" / "chief"
        shutil.rmtree(home.parent.parent, ignore_errors=True)
        home.mkdir(parents=True)
        env = p.env(HERMES_HOME=str(home), **({"CONTRACT_NETWORK": "1"} if network else {}))
        return run([str(p.python), "-B", str(REPO / "hermes" / "tests" / "contract" / script), str(p.root), *extra], env, allow_breakaway_job=breakaway_job)

    check("providers contract", lambda: contract("run_providers_contract.py"))
    check("persona contract", lambda: contract("run_persona_contract.py"))
    check("looks contract (faces, photos, pets)", lambda: contract("run_looks_contract.py"))
    check("fleet contract", lambda: contract("run_fleet_contract.py"))
    # A fresh install minting one helper per role type and running a helper's first card end to end (loopback test
    # model, no network), inside a breakaway-allowing job object when the host permits it.
    check("mint end-to-end contract", lambda: contract("run_mint_e2e_contract.py", breakaway_job=True))
    check("Fleet Health contract", lambda: contract("run_learning_contract.py"))
    check("routines contract", lambda: contract("run_routines_contract.py"))
    check("usage contract", lambda: contract("run_usage_contract.py"))
    check("tools contract (images, web search)", lambda: contract("run_tools_contract.py"))
    check("tool switches contract", lambda: contract("run_abilities_contract.py"))
    check("second brain contract", lambda: contract("run_second_brain_contract.py", str(work / "second-brain-work")))
    check("speech model contract" + (" + network" if args.network else ""), lambda: contract("run_speech_model_contract.py", network=args.network))
    check("bridge unit tests", lambda: run([str(p.python), "-B", "-m", "unittest", "discover", "-s", "hermes/tests"], p.env(), cwd=REPO))
    check("gateway start, bridge, stop", lambda: gateway_smoke(p, work))
    check(
        "chat controls (stop, steer, queue)",
        lambda: run(
            [str(p.python), "-B", str(REPO / "hermes" / "tests" / "contract" / "run_chat_controls_contract.py"), str(p.root), str(work / "controls")],
            p.env(),
            timeout=900,
        ),
        # Timing-sensitive (a live gateway, a scripted model, a stop mid-reply): one retry before calling an
        # upgrade blocked, since a blocked-upgrade issue stops the daily poll from trying that tag again.
        retries=1,
    )

    passed = all(ok for _, ok, _, _ in results)
    report = [
        f"## Compatibility suite: {'passed' if passed else 'FAILED'}",
        "",
        f"Payload: `{p.root.name}`",
        "",
        "| Check | Result | Time |",
        "| --- | --- | --- |",
    ]
    report += [f"| {name} | {'pass' if ok else '**FAIL**'} | {secs:.0f}s |" for name, ok, secs, _ in results]
    report += ["", "<details><summary>Details</summary>", ""]
    for name, ok, _, detail in results:
        # A failed check's FAIL lines come first, from the whole output: the tail alone can be all noise (a test
        # server's tracebacks once hid which chat-controls check failed).
        fails = [] if ok else [line for line in detail.splitlines() if line.lstrip().startswith("FAIL")][:20]
        head = ["Failed checks:", *fails, "", "Last lines:"] if fails else []
        report += [f"### {name}", "", "```", *head, detail[-3000:], "```", ""]
    report.append("</details>")
    text = "\n".join(report)
    if args.report:
        Path(args.report).write_text(text, encoding="utf-8")
    print(text if not passed else f"all {len(results)} checks passed")
    drop_user_path_under(work)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
