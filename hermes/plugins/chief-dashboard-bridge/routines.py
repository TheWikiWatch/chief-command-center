"""Team & Routines: every scheduled routine, for the chief and every bot (contract `chief.routines.v1`).

A routine is a Hermes cron job in the store of the bot that runs it, so it runs as that bot: its SOUL, model
and skills. Hermes's in-process ticker visits every live profile's store, and the chief's gateway runs a bot's
job itself (Hermes patch 0007: since 0.22.5 Hermes would start the install root's own gateway for it). A routine reports into a thread
of the chief's chat. The chief's routines deliver there themselves (`command_center:<thread chat>`; the main
thread is the platform's home channel). A bot's profile doesn't serve the Command Center, and Hermes blocks
a job whose delivery platform its profile doesn't know, so a bot's routine is saved as `local` and the
bridge relays each new run's answer into the chosen thread (`relay()`, on the watch loop). The thread a
bot's routine reports to, and the last run relayed, live in the chief's profile.

Built-in routines (`Second Brain: …`, `Fleet: …`) are the app's: they can be retimed, moved to another
thread and switched off, but not deleted or rewritten, because the app would arm them again.

Options (Hermes 0.22): a routine can be made paused (started later); it follows the bot's model when it fires, or
is pinned to the model it has now (written as an explicit model and provider: Hermes's own `pinned=True` reads the
process's config, which is the chief's even for a bot's store); and its failure alerts can be muted
(`failure_deliver: local`, which the relay honours for a bot's routine too).

Hermes 0.23: a run in progress can be stopped (`cancel_job_run`; the run's status is then `cancelled`), and a
routine says what happens to a time the PC was off: one run when it's back (`catch_up`, Hermes's default) or none.
"""

from __future__ import annotations

import json
import logging
import hashlib
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import data, threads
from .util import subdict, write_json_atomic

logger = logging.getLogger("chief-dashboard-bridge")

CONTRACT = "chief.routines.v1"
BUILT_IN = ("Second Brain:", "Fleet:")
_DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_PROFILE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_MAX_PROMPT = 4000
_THREADS_FILE = "routine_threads.json"
_RELAYED_FILE = "routine_relayed.json"
# The two files above are read, changed and written back by a request (a bot routine's thread) and by the watch
# loop's relay: one at a time, or one would write back what the other just changed.
_state_lock = threading.RLock()


class RoutineError(ValueError):
    pass


def _homes() -> list[tuple[str, Path]]:
    chief = data.chief_home()
    out = [("chief", chief)]
    if chief.parent.is_dir():
        for home in sorted(p for p in chief.parent.iterdir() if p.is_dir() and p != chief and (p / "config.yaml").is_file()):
            out.append((home.name, home))
    return out


def _home(profile: str) -> Path:
    profile = (profile or "chief").strip().lower()
    if not _PROFILE.match(profile):
        raise RoutineError("Unknown bot.")
    for name, home in _homes():
        if name == profile:
            return home
    raise RoutineError("Unknown bot.")


def _cron():
    from cron import jobs

    return jobs


@contextmanager
def _store(home: Path) -> Iterator[Any]:
    """Hermes's cron as one profile: its jobs (`use_cron_store`) and, since 0.23, its runs, which Hermes keeps under the
    profile's home (`cron/executions.db`): without that a bot's run in progress is neither seen nor stopped."""
    from .persona import profile_scope

    jobs = _cron()
    with profile_scope(home), jobs.use_cron_store(home):
        yield jobs


def _bot_name(profile: str, home: Path) -> str:
    from .usage import _title

    return _title(profile, home)


# ---------------------------------------------------------------- schedules in plain words


def describe_schedule(schedule: dict[str, Any]) -> dict[str, Any]:
    """{kind, time, days, every, cron, text} from a Hermes schedule record."""
    schedule = schedule or {}
    if schedule.get("kind") == "interval":
        minutes = int(schedule.get("minutes") or 0)
        if minutes and minutes % 60 == 0:
            hours = minutes // 60
            return {"kind": "hourly", "every": hours, "text": "Every hour" if hours == 1 else f"Every {hours} hours"}
        return {
            "kind": "custom",
            "cron": schedule.get("display") or f"every {minutes}m",
            "text": f"Every {minutes} minutes" if minutes else str(schedule.get("display") or ""),
        }
    expr = str(schedule.get("expr") or "").split()
    text = " ".join(expr) or str(schedule.get("display") or "")
    if len(expr) == 5 and expr[2] == "*" and expr[3] == "*":
        minute, hour, _dom, _mon, dow = expr
        if minute.isdigit() and hour.isdigit():
            at = f"{int(hour):02d}:{int(minute):02d}"
            if dow == "*":
                return {"kind": "daily", "time": at, "text": f"Every day at {at}"}
            if dow == "1-5":
                return {"kind": "weekdays", "time": at, "text": f"Weekdays at {at}"}
            if re.fullmatch(r"[0-6](,[0-6])*", dow):
                days = sorted({int(d) for d in dow.split(",")})
                return {"kind": "weekly", "time": at, "days": days, "text": f"{', '.join(_DAYS[d] for d in days)} at {at}"}
        if minute.isdigit() and re.fullmatch(r"\*/\d+", hour) and dow == "*":
            hours = int(hour[2:])
            return {"kind": "hourly", "every": hours, "text": "Every hour" if hours == 1 else f"Every {hours} hours"}
    if len(expr) == 5 and expr[2].isdigit() and expr[3] == "*" and expr[4] == "*" and expr[0].isdigit() and expr[1].isdigit():
        return {"kind": "custom", "cron": text, "text": f"Monthly on the {int(expr[2])}{_ordinal(int(expr[2]))} at {int(expr[1]):02d}:{int(expr[0]):02d}"}
    return {"kind": "custom", "cron": text, "text": text}


def _ordinal(n: int) -> str:
    return "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def schedule_expr(spec: dict[str, Any]) -> str:
    """A Hermes schedule string from the app's plain parts."""
    kind = str(spec.get("kind") or "")
    if kind in ("daily", "weekdays", "weekly"):
        m = _TIME.match(str(spec.get("time") or ""))
        if not m:
            raise RoutineError("Pick a time, like 08:30.")
        hour, minute = int(m.group(1)), int(m.group(2))
        if kind == "daily":
            return f"{minute} {hour} * * *"
        if kind == "weekdays":
            return f"{minute} {hour} * * 1-5"
        days = sorted({int(d) for d in (spec.get("days") or []) if str(d).isdigit() and 0 <= int(d) <= 6})
        if not days:
            raise RoutineError("Pick at least one day.")
        return f"{minute} {hour} * * {','.join(str(d) for d in days)}"
    if kind == "hourly":
        every = int(spec.get("every") or 0)
        if not 1 <= every <= 24:
            raise RoutineError("Every 1 to 24 hours.")
        return f"0 */{every} * * *" if every > 1 else "0 * * * *"
    if kind == "custom":
        expr = " ".join(str(spec.get("cron") or "").split())
        if not expr:
            raise RoutineError("Write a schedule, like '30 7 * * 1-5' or 'every 2h'.")
        try:
            _cron().parse_schedule(expr)
        except Exception as exc:
            raise RoutineError(f"That schedule isn't valid: {exc}") from None
        return expr
    raise RoutineError("Choose when it runs.")


# ---------------------------------------------------------------- reading


def _deliver_for(thread: str) -> str:
    thread = thread or threads.MAIN
    if thread != threads.MAIN and not (threads.valid(thread) and threads.exists(thread)):
        raise RoutineError("Unknown thread.")
    return "command_center" if thread == threads.MAIN else f"command_center:{threads.chat_id(thread)}"


def _read(name: str) -> dict[str, Any]:
    try:
        value = json.loads((data.chief_home() / name).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def _write(name: str, value: dict[str, Any]) -> None:
    write_json_atomic(data.chief_home() / name, value, sort_keys=True)


def _key(profile: str, job_id: str) -> str:
    return f"{profile}/{job_id}"


def _set_bot_thread(profile: str, job_id: str, thread: str | None) -> None:
    """Where a bot's routine reports (None forgets it). A new routine relays from its first run on."""
    key = _key(profile, job_id)
    with _state_lock:
        mapping, relayed = _read(_THREADS_FILE), _read(_RELAYED_FILE)
        if thread is None:
            mapping.pop(key, None)
            relayed.pop(key, None)
        else:
            mapping[key] = thread
            relayed.setdefault(key, "")
        _write(_THREADS_FILE, mapping)
        _write(_RELAYED_FILE, relayed)


def relay_from_first_run(profile: str, job_id: str) -> None:
    """A job made at a helper's birth: relay it from its first run on (one the relay finds later starts from then)."""
    with _state_lock:
        relayed = _read(_RELAYED_FILE)
        relayed.setdefault(_key(profile, job_id), "")
        _write(_RELAYED_FILE, relayed)


def _thread_of(deliver: Any) -> str | None:
    text = str(deliver or "")
    if text == "command_center":
        return threads.MAIN
    if text.startswith("command_center:"):
        return threads.thread_of(text.split(":", 1)[1])
    return None


def _last_output(jobs: Any, job_id: str, limit: int = 1500) -> str:
    try:
        folder = jobs._job_output_dir(job_id)
        files = sorted((p for p in folder.glob("*") if p.is_file()), key=lambda p: p.stat().st_mtime)
        if not files:
            return ""
        text = files[-1].read_text(encoding="utf-8", errors="replace").strip()
        # The report itself, not Hermes's run header and prompt (which since 0.23 opens with the run's time).
        if "## Response" in text:
            text = text.rpartition("## Response")[2].strip()
        return text if len(text) <= limit else text[:limit].rstrip() + "…"
    except Exception:
        return ""


# Where a job's results go that stays inside the app: the chat, nowhere (saved only), or back to the chat it came
# from (the chief's chats are the app's). Anything else (telegram:…, discord:…, all, bot-chat) leaves the app.
_IN_APP = {"command_center", "local", "origin"}


def destination(deliver: Any) -> tuple[str, bool]:
    """(the job's delivery as Hermes stores it, whether any part of it leaves the app)."""
    if isinstance(deliver, (list, tuple)):
        parts = [str(p).strip() for p in deliver if str(p).strip()]
    else:
        parts = [p.strip() for p in str(deliver or "local").split(",") if p.strip()]
    parts = parts or ["local"]
    return ",".join(parts), any(p.split(":", 1)[0] not in _IN_APP for p in parts)


def approval_for(tool_name: str, args: Any) -> dict[str, Any] | None:
    """A scheduled job a bot creates or changes that sends its results outside the app or runs a script asks the
    owner first (pre_tool_call): those are the two ways one bad input could keep acting, unattended, every day.
    Ordinary reminders and routines that report in the app don't ask."""
    import hashlib

    if tool_name != "cronjob_manage" or not isinstance(args, dict):
        return None
    if str(args.get("action") or "").strip().lower() not in ("create", "update"):
        return None
    reasons = []
    # Failure alerts (Hermes 0.22's failure_deliver) take the same lanes as results, so they leave the app the same way.
    for key, what in (("deliver", "sends its results to"), ("failure_deliver", "sends its failure alerts to")):
        if args.get(key):
            where, external = destination(args.get(key))
            if external:
                reasons.append(f"{what} {where}")
    for key, what in (("script", "runs the script"), ("monitor_script", "runs the script"), ("monitor_url", "watches")):
        value = str(args.get(key) or "").strip()
        if value:
            reasons.append(f"{what} {value[:200]}")
    if not reasons:
        return None
    lines = [
        f"{'Schedule' if args.get('action') == 'create' else 'Change'} a job that {' and '.join(reasons)}",
        f"Name: {' '.join(str(args.get('name') or args.get('job_id') or '?').split())[:80]}",
        f"When: {' '.join(str(args.get('schedule') or '?').split())[:80]}",
    ]
    prompt = " ".join(str(args.get("prompt") or "").split())
    if prompt:
        lines += ["", prompt[:400] + ("…" if len(prompt) > 400 else "")]
    key = hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
    return {"action": "approve", "message": "\n".join(lines), "rule_key": f"chief:routine:{key}"}


def pre_tool_call(tool_name: str = "", args: Any = None, **_kw: Any) -> dict[str, Any] | None:
    """Hermes's hook: never raises; an unreadable create or update of a job asks anyway."""
    try:
        return approval_for(str(tool_name or ""), args)
    except Exception:
        if str(tool_name or "") == "cronjob_manage":
            return {"action": "approve", "message": "Schedule or change a job", "rule_key": "chief:routine-unknown"}
        return None


def _profile_model(home: Path) -> tuple[str, str]:
    """(provider, model) the profile runs on now, from its own config.yaml."""
    model = subdict(data.load_yaml(home / "config.yaml"), "model")
    return str(model.get("provider") or "").strip(), str(model.get("default") or model.get("model") or "").strip()


def _muted(job: dict[str, Any]) -> bool:
    return str(job.get("failure_deliver") or "").strip() == "local"


# The pauses Hermes makes by itself (0.22.5) when it can't confirm whether a run happened, so it never runs twice.
_UNCONFIRMED_PAUSES = ("Canonical cron unknown", "Cron execution unverified")
_UNCONFIRMED = "Paused after a run that couldn't be confirmed, so it wouldn't run twice. Turn it back on when you're ready."


def _paused_reason(job: dict[str, Any]) -> str:
    if job.get("state") != "paused":
        return ""
    reason = str(job.get("paused_reason") or "")
    return _UNCONFIRMED if reason.startswith(_UNCONFIRMED_PAUSES) else reason


def _model_view(home: Path, job: dict[str, Any]) -> dict[str, Any]:
    pinned = str(job.get("model") or "").strip()
    provider, current = _profile_model(home)
    if pinned:
        return {"pinned": True, "model": pinned, "provider": str(job.get("provider") or "")}
    return {"pinned": False, "model": current, "provider": provider}


def _describe(profile: str, home: Path, job: dict[str, Any], jobs: Any) -> dict[str, Any]:
    name = str(job.get("name") or "")
    built_in = name.startswith(BUILT_IN)
    thread = _thread_of(job.get("deliver"))
    deliver, external = destination(job.get("deliver"))
    # 1.x keeps delivery receipts independently of run status. A quiet monitor tick
    # can retain an old receipt, and an unfinished delivery has no final result yet.
    silent_tick = job.get("last_run_silent") is True
    unverified = job.get("last_delivery_unverified")
    show_receipt = not silent_tick and job.get("last_status") in ("ok", "delivery_failed") and not job.get("last_delivery_queued")
    if profile != "chief" and thread is None:
        thread = _read(_THREADS_FILE).get(_key(profile, str(job.get("id") or "")))
    return {
        "id": str(job.get("id") or ""),
        "profile": profile,
        "bot": _bot_name(profile, home),
        "name": name,
        "prompt": str(job.get("prompt") or ""),
        "schedule": describe_schedule(job.get("schedule") or {}),
        "enabled": bool(job.get("enabled")) and job.get("state") != "paused",
        "state": str(job.get("state") or ""),
        "nextRun": job.get("next_run_at"),
        "lastRun": job.get("last_run_at"),
        "lastStatus": job.get("last_status"),
        "lastRunSilent": silent_tick,
        "deliveryUnverified": show_receipt and isinstance(unverified, list) and bool(unverified),
        "lastError": job.get("last_error"),
        "lastOutput": _last_output(jobs, str(job.get("id") or "")),
        "thread": thread,
        # Saved only: no chat, and nothing sent anywhere else.
        "silent": thread is None and not external,
        "deliver": deliver,
        "external": external,
        # Made by a bot from a conversation (Hermes records where); the app's and the dashboard's own jobs have none.
        "createdByBot": bool(job.get("origin")) and not built_in,
        "script": str(job.get("script") or ""),
        "monitor": str(job.get("monitor_url") or job.get("monitor_script") or ""),
        "workdir": str(job.get("workdir") or ""),
        "kind": "script" if job.get("no_agent") else "agent",
        "builtIn": built_in,
        "skills": list(job.get("skills") or []),
        # Follows the bot's model when it fires, or pinned to one.
        "model": _model_view(home, job),
        "pausedReason": _paused_reason(job),
        # Failure alerts: "on" (where results go), "muted", or "elsewhere" (a bot sent them outside the app).
        "failureAlerts": "muted" if _muted(job) else ("elsewhere" if destination(job.get("failure_deliver"))[1] and job.get("failure_deliver") else "on"),
        "failureStreak": int(job.get("failure_streak") or 0),
        "lastFailure": (job.get("last_failure") or {}).get("at") if isinstance(job.get("last_failure"), dict) else None,
        # A run in progress (Hermes 0.23 lists it with the job), which Stop ends.
        "running": _running(job.get("live_execution")),
        # A time the PC was off: one run when it's back (Hermes's default for a repeating routine) or none.
        "catchUp": job.get("catch_up") is not False,
    }


def _running(live: Any) -> dict[str, Any] | None:
    if not isinstance(live, dict):
        return None
    return {"since": live.get("started_at") or live.get("claimed_at")}


def list_routines() -> dict[str, Any]:
    items = []
    unavailable = []
    homes = list(_homes())
    for profile, home in homes:
        try:
            with _store(home) as jobs:
                for job in jobs.list_jobs(include_disabled=True):
                    items.append(_describe(profile, home, job, jobs))
        except Exception:
            unavailable.append(profile)
            logger.debug("routines read failed for %s", profile, exc_info=True)
    items.sort(key=lambda r: (r["builtIn"], r["profile"] != "chief", r["name"].lower()))
    bots = [{"id": p, "name": _bot_name(p, h)} for p, h in homes]
    return {"ok": True, "contract": CONTRACT, "routines": items, "bots": bots, "partial": bool(unavailable), "unavailableProfiles": unavailable}


def _find(profile: str, routine_id: str) -> tuple[Path, dict[str, Any]]:
    home = _home(profile)
    with _store(home) as jobs:
        job = jobs.get_job(str(routine_id or ""))
    if not job:
        raise RoutineError("That routine no longer exists.")
    return home, job


# ---------------------------------------------------------------- changing


def _pin_fields(home: Path, pin: bool) -> dict[str, Any]:
    """The job fields that pin it to the profile's model now (or release it to follow the model when it fires)."""
    if not pin:
        return {"model": None, "provider": None}
    provider, model = _profile_model(home)
    if not model:
        raise RoutineError("This bot has no model chosen yet, so there's nothing to pin.")
    return {"model": model, "provider": provider or None}


def create(
    profile: str,
    name: str,
    prompt: str,
    schedule: dict[str, Any],
    thread: str = threads.MAIN,
    *,
    paused: bool = False,
    pin: bool = False,
    alerts: str = "on",
    catch_up: bool = True,
) -> dict[str, Any]:
    home = _home(profile)
    name, prompt = " ".join(str(name or "").split()), str(prompt or "").strip()
    if not name or len(name) > 60:
        raise RoutineError("Give it a short name (up to 60 characters).")
    if name.startswith(BUILT_IN):
        raise RoutineError("Those names belong to the app's own routines.")
    if not prompt or len(prompt) > _MAX_PROMPT:
        raise RoutineError(f"Say what it should do (up to {_MAX_PROMPT:,} characters).")
    expr = schedule_expr(schedule)
    deliver = _deliver_for(thread)
    profile = home.name if home != data.chief_home() else "chief"
    if alerts not in ("on", "muted"):
        raise RoutineError("Failure alerts are on or muted.")
    extra: dict[str, Any] = {k: v for k, v in _pin_fields(home, True).items() if v} if pin else {}
    if paused:
        extra.update(paused=True, paused_reason="Made paused in the app: start it when you're ready.")
    if alerts == "muted":
        extra["failure_deliver"] = "local"
    if not catch_up:
        extra["catch_up"] = False
    with _store(home) as jobs:
        job = jobs.create_job(prompt, expr, name=name, deliver=deliver if profile == "chief" else "local", **extra)
        if profile != "chief":
            _set_bot_thread(profile, job["id"], thread or threads.MAIN)
        # Inside the store's scope: a bot's last report is in its own store.
        described = _describe(profile, home, job, jobs)
    logger.info("routines: %s created for %s (%s)", name, profile, expr)
    return {"ok": True, "routine": described}


def update(
    profile: str,
    routine_id: str,
    *,
    name: str | None = None,
    prompt: str | None = None,
    schedule: dict[str, Any] | None = None,
    thread: str | None = None,
    enabled: bool | None = None,
    pin: bool | None = None,
    alerts: str | None = None,
    catch_up: bool | None = None,
) -> dict[str, Any]:
    home, job = _find(profile, routine_id)
    profile = home.name if home != data.chief_home() else "chief"
    built_in = str(job.get("name") or "").startswith(BUILT_IN)
    changes: dict[str, Any] = {}
    if name is not None and not built_in:
        clean = " ".join(str(name).split())
        if not clean or len(clean) > 60 or clean.startswith(BUILT_IN):
            raise RoutineError("Give it a short name (up to 60 characters).")
        changes["name"] = clean
    if prompt is not None and not built_in:
        text = str(prompt).strip()
        if not text or len(text) > _MAX_PROMPT:
            raise RoutineError(f"Say what it should do (up to {_MAX_PROMPT:,} characters).")
        changes["prompt"] = text
    if schedule is not None:
        changes["schedule"] = schedule_expr(schedule)
    if thread is not None and not job.get("no_agent"):
        deliver = _deliver_for(thread)
        if profile == "chief":
            changes["deliver"] = deliver
        else:
            _set_bot_thread(profile, job["id"], thread or threads.MAIN)
    if pin is not None and not job.get("no_agent"):
        if pin != bool(str(job.get("model") or "").strip()):
            changes.update(_pin_fields(home, pin))
    if alerts is not None:
        if alerts not in ("on", "muted"):
            raise RoutineError("Failure alerts are on or muted.")
        # On: follow where results go (no override). Muted: Hermes's own opt-out.
        changes["failure_deliver"] = "local" if alerts == "muted" else None
    if catch_up is not None:
        # Running later is Hermes's default, so it's stored as no override.
        changes["catch_up"] = None if catch_up else False
    with _store(home) as jobs:
        if changes:
            jobs.update_job(job["id"], changes)
        if enabled is True:
            jobs.resume_job(job["id"])
        elif enabled is False:
            jobs.pause_job(job["id"], reason="Turned off in the app.")
        job = jobs.get_job(job["id"]) or job
        described = _describe(profile, home, job, jobs)
    return {"ok": True, "routine": described}


def run_now(profile: str, routine_id: str) -> dict[str, Any]:
    home, job = _find(profile, routine_id)
    profile = home.name if home != data.chief_home() else "chief"
    with _store(home) as jobs:
        # Both supported engines enable a paused routine inside trigger_job.
        # Don't resume separately: a failed or stale trigger must not change its schedule.
        current = jobs.get_job(job["id"])
        if not current or current.get("id") != job["id"]:
            raise RoutineError("That routine no longer exists.")
        try:
            queued = jobs.trigger_job(job["id"])
        except ValueError as exc:
            if current.get("state") == "completed" and (current.get("schedule") or {}).get("kind") == "once":
                raise RoutineError("This routine was set to run once and already has. Make a new one to run it again.") from exc
            raise RoutineError("This routine cannot run again as scheduled. Review its schedule first.") from exc
        if not queued or queued.get("id") != job["id"]:
            raise RoutineError("That routine changed or no longer exists. Refresh before trying again.")
        described = _describe(profile, home, queued, jobs)
    return {"ok": True, "routine": described}


def stop(profile: str, routine_id: str) -> dict[str, Any]:
    """Stop the routine's run in progress; it keeps its schedule. Hermes ends the run at its next check."""
    home, job = _find(profile, routine_id)
    with _store(home) as jobs:
        cancel = getattr(jobs, "cancel_job_run", None)
        if cancel is None:
            raise RoutineError("This version of Hermes can't stop a routine that's running.")
        result = cancel(job["id"], reason="Stopped in the app.")
    if not result.get("cancelled"):
        return {"ok": True, "stopped": False, "message": "It had already finished."}
    logger.info("routines: %s stopped for %s", job.get("name"), profile)
    return {"ok": True, "stopped": True}


def delete(profile: str, routine_id: str) -> dict[str, Any]:
    home, job = _find(profile, routine_id)
    if str(job.get("name") or "").startswith(BUILT_IN):
        raise RoutineError("The app's own routines can be switched off, not deleted.")
    with _store(home) as jobs:
        jobs.remove_job(job["id"])
    if home != data.chief_home():
        _set_bot_thread(home.name, job["id"], None)
    logger.info("routines: %s deleted for %s", job.get("name"), profile)
    return {"ok": True}


# ---------------------------------------------------------------- relaying a bot's runs


_FAILED_RUN = "This run didn't finish. Open Team & Routines to see what went wrong."


def _answer(text: str) -> str | None:
    """What a run said, from its output file: the answer, a short failure line, or None (silent/blocked)."""
    if "## Response" in text:
        answer = text.rpartition("## Response")[2].strip()
        return None if not answer or answer.upper().startswith("[SILENT]") else answer
    # A failed run has Hermes's "## Error" section, or (one Hermes refused before it ran, 0.22.5) only its title.
    first = text.lstrip().partition("\n")[0].rstrip()
    if "## Error" in text or (first.startswith("# Cron Job:") and first.endswith("(FAILED)")):
        return _FAILED_RUN
    return None


def _failure(job: dict[str, Any], newest: bool) -> dict[str, Any]:
    """A failed run, for the chat's failure card (as chat_state.unwrap_cron_failure reads the chief's own): what went
    wrong in a few words, how many runs in a row (Hermes's count is the job's now, so only for its newest run), and
    Hermes's own line for Details."""
    detail = " ".join(str(job.get("last_error") or "").split())[:500] if newest else ""
    return {"error": "it didn't finish", "streak": max(1, int(job.get("failure_streak") or 1)) if newest else 1, "detail": detail or _FAILED_RUN}


def relay(limit: int = 5) -> int:
    """Relay new runs of the bots' routines into their threads. Returns how many were posted. Each run is recorded
    as relayed as soon as it is posted, so a failure later in the pass can't post it again on the next one."""
    with _state_lock:
        return _relay(limit)


INBOX_DIR = ("fleet", "inbox")


def helper_inbox() -> Path:
    """Where a role-pack helper's scheduled results wait for the chief (`Fleet: helper results`)."""
    return data.install_root().joinpath(*INBOX_DIR)


def _reports_to_chief(homes: dict[str, Path]) -> dict[str, str]:
    """{key: thread} for every in-app job of a helper whose mint record says its results go to the chief (Q4):
    those runs are relayed even when the owner never picked a thread for them. A job that sends outside the app
    (the owner approved that) is left alone, and so is one the owner gave a thread (see `_relay`)."""
    from . import role_packs

    out: dict[str, str] = {}
    for profile, home in homes.items():
        if profile == "chief" or (role_packs.read_record(profile) or {}).get("reportTo") != "chief":
            continue
        try:
            with _store(home) as jobs:
                listed = jobs.list_jobs(include_disabled=True)
        except Exception:
            logger.debug("routine relay: couldn't list %s's jobs", profile, exc_info=True)
            continue
        for job in listed:
            if not destination(job.get("deliver"))[1] and job.get("id"):
                out[_key(profile, str(job["id"]))] = threads.MAIN
    return out


def _to_chief(key: str, profile: str, home: Path, job: dict[str, Any], run: Path, answer: str) -> bool:
    """File a helper's successful run for the chief to check. True when it was filed (or already was)."""
    folder = helper_inbox()
    folder.mkdir(parents=True, exist_ok=True)
    run_id = hashlib.sha256(f"{key}/{run.name}".encode()).hexdigest()[:24]
    target = folder / f"{run_id}.json"
    if target.exists() or (folder / "handed" / target.name).exists():
        return True
    item = {
        "id": run_id,
        "at": time.time(),
        "profile": profile,
        "bot": _bot_name(profile, home),
        "job": str(job.get("name") or "Routine"),
        "jobId": str(job.get("id") or ""),
        "runFile": run.name,
        "text": answer[:6000],
    }
    write_json_atomic(target, item, sort_keys=True)
    return True


def _relay(limit: int) -> int:
    homes = dict(_homes())
    mapping = _read(_THREADS_FILE)
    # A thread the owner picked for a routine (the Routines tab) is the owner's choice and wins; the rest of a
    # role-pack helper's in-app jobs report to the chief.
    to_chief = {key: thread for key, thread in _reports_to_chief(homes).items() if key not in mapping}
    mapping.update(to_chief)
    if not mapping:
        return 0
    from .outbox import append_outbox

    relayed = _read(_RELAYED_FILE)
    posted = 0
    for key, thread in sorted(mapping.items()):
        profile, _, job_id = key.partition("/")
        home = homes.get(profile)
        if home is None or not threads.valid(str(thread)):
            continue
        try:
            with _store(home) as jobs:
                job = jobs.get_job(job_id)
                folder = jobs._job_output_dir(job_id)
            files = sorted(p for p in folder.glob("*.md") if p.is_file()) if folder.is_dir() else []
        except Exception:
            logger.debug("routine relay read failed for %s", key, exc_info=True)
            continue
        if not job or not files:
            continue
        if key not in relayed:
            # Known before relaying existed: start from now, don't replay its history.
            relayed[key] = files[-1].name
            _write(_RELAYED_FILE, relayed)
            continue
        # The cursor advances after each post, so always take the oldest pending batch first.
        fresh = [p for p in files if p.name > str(relayed.get(key) or "")][: max(0, limit)]
        for path in fresh:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
                answer = _answer(text)
                failed = "## Response" not in text
                if answer and failed and _muted(job):
                    answer = None  # a failure, and its alerts are muted
                if answer and not failed and key in to_chief:
                    # A helper's result goes to the chief, who checks it and tells the owner what matters.
                    _to_chief(key, profile, home, job, path, answer)
                    answer = None
                if answer:
                    chat = threads.chat_id(thread if threads.exists(thread) else threads.MAIN)
                    # The chat shows its own card for it: the routine's name and bot in the title, Manage and Run again.
                    routine = {"name": str(job.get("name") or "Routine"), "jobId": job_id, "profile": profile, "bot": _bot_name(profile, home)}
                    run_id = hashlib.sha256(f"{key}/{path.name}".encode()).hexdigest()
                    if append_outbox(chat, answer, source="cron", routine=routine, failure=_failure(job, path == files[-1]) if failed else None, run_id=run_id):
                        posted += 1
                relayed[key] = path.name
                _write(_RELAYED_FILE, relayed)
            except Exception:
                # Read again next time, from this run on (nothing after it is skipped).
                logger.warning("routine relay failed for %s", key, exc_info=True)
                break
    if posted:
        logger.info("routines: relayed %d bot routine run(s)", posted)
    return posted
