"""What the chat shows besides transcript rows: the chief's open question, notices, and its current step.

- **Question** (`pending_clarify` / `resolve_clarify`): Hermes's `clarify` tool blocks the turn until the
  owner answers. The entry lives in Hermes's own registry (`tools.clarify_gateway`); the dashboard shows
  it as a card and answers through the same resolver a chat platform's buttons use.
- **Choice** (`pending_choice` / `choose`): a choice Hermes offers as buttons where a platform has them (after a
  plan limit, the plan's model to switch to; `/model`, `/reasoning`, `/fast`). The adapter keeps the newest per
  chat with Hermes's callback; a tap runs the callback on the gateway's loop, and Hermes's answer is posted.
- **Notices** (`notices`): messages the gateway sent that are not transcript rows (scheduled-job results,
  gateway notices). The adapter writes every send to the outbox; a send whose text is a transcript reply
  is a reply, not a notice. Busy "⏳ Working" notices are never shown as notices.
- **Step** (`activity`): what the running turn is doing, in plain words, from its newest rows.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .data import _message_session_id, _shown, chief_home
from .util import subdict, sublist

logger = logging.getLogger("chief-dashboard-bridge")

# ----------------------------------------------------------------------------- question (clarify)


def _without_skip_hint(question: str) -> str:
    """The question without the line Hermes 0.22 adds for chat apps ('Reply "skip" to skip this question.', in the
    owner's language): the dashboard's card has its own way to answer, so the line would only confuse."""
    head, sep, last = question.rpartition("\n")
    if not sep:
        return question
    try:
        from agent.i18n import t

        hint = str(t("gateway.clarify.skip_hint") or "").strip()
    except Exception:
        hint = ""
    # Every translation quotes the word itself ("skip", „skip“, «skip»…): enough when Hermes's own text isn't at hand.
    if (hint and last.strip() == hint) or re.search(r"[\"'“„«‘]skip[\"'”“»’]", last):
        return head.rstrip()
    return question


def _clarify_module():
    # Only the gateway's active waiter can be resolved. Do not construct another registry.
    return sys.modules.get("approval.clarify_gateway") or sys.modules.get("tools.clarify_gateway")


def pending_clarify(session_key: str) -> dict[str, Any] | None:
    """The oldest unanswered question the chief asked in this session, or None."""
    if not session_key:
        return None
    try:
        cg = _clarify_module()
        if cg is None:
            raise LookupError("Question unavailable")
    except Exception:
        return None
    try:
        entry = cg.get_pending_for_session(session_key, include_choice_prompts=True)
        if entry is None or entry.event.is_set() or getattr(entry, "session_key", session_key) != session_key:
            return None
        if cg is sys.modules.get("approval.clarify_gateway") or hasattr(entry, "authority"):
            from . import identity
            from .data import _allowed_user_id
            from gateway import approval_actor

            actor = _allowed_user_id() if ":discord:dm:" in session_key else identity.owner_id()
            if not actor or approval_actor.clarify_refusal(entry.clarify_id, actor) is not None:
                return None
        return {
            "id": str(entry.clarify_id),
            "question": _without_skip_hint(str(entry.question or "")),
            "choices": [str(c) for c in (entry.choices or [])],
            "multi": bool(entry.multi_select),
        }
    except Exception:
        logger.debug("pending clarify read failed", exc_info=True)
        return None


def resolve_clarify(session_key: str, clarify_id: str, answer: Any) -> dict[str, Any]:
    """Answer the open question: a choice (its text), several choices (a list, multi-select), or the
    owner's own words. Only the question that is open for this session can be answered."""
    clarify_id = str(clarify_id or "").strip()
    if not clarify_id:
        return {"ok": False, "error": "Which question?"}
    pending = pending_clarify(session_key)
    if not pending or pending["id"] != clarify_id:
        return {"ok": False, "code": "gone", "error": "That question is no longer open."}
    choices = pending["choices"]
    if isinstance(answer, list):
        picked = [str(a).strip() for a in answer if str(a).strip()]
        if not pending["multi"] or not picked or len(set(picked)) != len(picked) or any(p not in choices for p in picked):
            return {"ok": False, "error": "Pick from the listed choices."}
        response = json.dumps(picked, ensure_ascii=False)
    else:
        response = str(answer or "").strip()
        if not response:
            return {"ok": False, "error": "Type an answer first."}
        if len(response) > 4000:
            return {"ok": False, "error": "That answer is too long."}
        if pending["multi"] and response in choices:
            response = json.dumps([response], ensure_ascii=False)
    try:
        cg = _clarify_module()
        if cg is None:
            raise LookupError("Question unavailable")

        if not cg.resolve_gateway_clarify(clarify_id, response):
            return {"ok": False, "code": "gone", "error": "That question is no longer open."}
    except Exception:
        logger.warning("resolve clarify failed", exc_info=True)
        return {"ok": False, "error": "The answer didn't reach the chief."}
    return {"ok": True}


def asked_from_tool_row(content: Any) -> list[dict[str, Any]]:
    """A finished `clarify` call's result, as the questions and the owner's answers (empty if not one)."""
    try:
        data = json.loads(content) if isinstance(content, str) else content
    except (TypeError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    responses = data.get("responses")
    items = responses if isinstance(responses, list) else [data]
    out = []
    for item in items:
        if not isinstance(item, dict) or "question" not in item or "user_response" not in item:
            return []
        answer = item.get("user_response")
        out.append(
            {
                "question": str(item.get("question") or ""),
                "choices": [str(c) for c in (item.get("choices_offered") or [])],
                "answer": [str(a) for a in answer] if isinstance(answer, list) else str(answer or ""),
            }
        )
    if out and data.get("timed_out"):
        for item in out:
            item.setdefault("unanswered", not item["answer"])
    return out


# ----------------------------------------------------------------------------- choice (Hermes's quick buttons)

# An offer is good for a while; Hermes's own callback also refuses a stale one (a newer turn ran since).
_CHOICE_TTL = 30 * 60
_choices: dict[str, dict[str, Any]] = {}
_choice_lock = threading.Lock()


def record_choice(chat_id: str, title: str, choices: list[dict[str, Any]], callback: Any, loop: Any) -> str:
    """Keep the newest offer for a chat (it replaces any earlier one): the card's title, its choices
    ({value, label, current}), and Hermes's callback with the loop it must run on."""
    import secrets

    cid = secrets.token_hex(6)
    with _choice_lock:
        _choices[chat_id] = {"id": cid, "title": title, "choices": choices, "at": time.time(), "callback": callback, "loop": loop}
    return cid


def pending_choice(chat_id: str) -> dict[str, Any] | None:
    """The open offer in a chat, as the card shows it, or None."""
    with _choice_lock:
        offer = _choices.get(chat_id)
        if offer is not None and time.time() - offer["at"] > _CHOICE_TTL:
            _choices.pop(chat_id, None)
            offer = None
    return None if offer is None else {"id": offer["id"], "title": offer["title"], "choices": offer["choices"], "at": offer["at"]}


def choose(chat_id: str, cid: str, value: str, timeout: float = 45.0) -> dict[str, Any]:
    """The owner tapped a choice: run Hermes's callback with it on the gateway's loop and post Hermes's answer in the
    chat (as its other platforms do). An offer that's gone, or a value it didn't offer, is refused."""
    import asyncio

    with _choice_lock:
        offer = _choices.get(chat_id)
        if offer is None or offer["id"] != cid or time.time() - offer["at"] > _CHOICE_TTL:
            return {"ok": False, "code": "gone", "error": "That choice is no longer open."}
        if value not in {c["value"] for c in offer["choices"]}:
            return {"ok": False, "error": "Pick one of the choices."}
        _choices.pop(chat_id, None)
    try:
        answer = asyncio.run_coroutine_threadsafe(offer["callback"](value), offer["loop"]).result(timeout)
    except Exception as exc:
        logger.warning("choice callback failed: %s", type(exc).__name__)
        return {"ok": False, "error": "That didn't work. Try again."}
    message = str(answer or "").strip()
    if message:
        from .outbox import append_outbox

        append_outbox(chat_id, message, source="send")
    return {"ok": True, "message": message}


# ----------------------------------------------------------------------------- notices

# Hermes's lines the app shows its own way, so never as notices or phone alerts: the "⏳ Working — N min" heartbeat
# (the chat's step line); its acknowledgements of a message sent while the chief works (the app tags it "Added while
# working" or shows it queued); 0.22.5's "your message is saved" lines (the app has its restart banner and its own
# queue) and its "Discarded N lost turn(s)" (the paused card's Continue says Done). Hermes's refusals ("…was not
# processed", "…not accepting new work…", "Nothing to discard…") still show: those didn't happen.
_BUSY = re.compile(
    r"^\s*(?:⏳\s*(?:Working\b|Queued for the next turn|Subagent working|Compressing context"
    r"|Hermes is restarting — your message is saved|Your message is saved and will be answered|Gateway [\w ]+? — queued for the next turn)"
    r"|⏩\s*(?:Steered into current run|Steer queued)|⚡\s*Interrupting current task|🗑️?\s*Discarded \d+ lost turn"
    # Hermes 0.23's first line about a refused message (agent/turn_recovery.py); its full reply follows as the refusal card.
    r"|❌\s*The provider's safety filter refused this request"
    # Hermes's answer to a message taken back (`/undo`): the chat has already dropped it.
    r"|↩️?\s*Undid \d+ turn)"
)
# Hermes 0.22.5 pauses a conversation whose turn a crash or a forced stop cut off: the next message is saved, not
# answered, until the owner drops the lost turn (/discard) or starts fresh (gateway/session_ingress.pause_notice).
_PAUSED = re.compile(r"^\s*⏸️?\s*This conversation is paused:")
_LOST_TURN = "did not finish when Hermes restarted"
_SPACE = re.compile(r"\s+")
# Hermes 0.23 takes a reply's image tags out of the text it sends and hands the images over apart
# (gateway/platforms/base.py extract_images); the stored reply keeps them, so both are compared without.
_IMAGE_TAGS = re.compile(r"!\[[^\]]*\]\(https?://[^\s)]+\)|<img\s+src=[\"']?https?://[^\s\"'<>]+[\"']?\s*/?>\s*(?:</img>)?")


def paused_conversation(text: str) -> dict[str, bool] | None:
    """Hermes's notice that this conversation is paused, as {lostTurn}: a turn a restart cut off (Continue drops it),
    or a saved message Hermes couldn't send (only starting fresh helps). None for any other text."""
    if not _PAUSED.match(str(text or "")):
        return None
    return {"lostTurn": _LOST_TURN in str(text)}


def _norm(text: str) -> str:
    return _SPACE.sub(" ", str(text or "")).strip()


def _reply_key(text: str) -> str:
    """A reply's text as sends and stored rows are compared: normalized, without image tags (see _IMAGE_TAGS)."""
    return _norm(_IMAGE_TAGS.sub(" ", str(text or "")))


def _reply_texts(session_key: str, since: float) -> tuple[list[str], set[str]]:
    """Assistant texts of this session from `since` on (normalized), and the files they showed, to tell
    replies from notices."""
    db_path = chief_home() / "state.db"
    if not session_key or not db_path.is_file():
        return [], set()
    try:
        conn = sqlite3.connect(db_path.absolute().as_uri() + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            sid = _message_session_id(conn, session_key)
            # Only what the chat shows: a reply Hermes took back (a refused turn's answer) is delivered as a notice.
            # Hermes's timestamp is REAL, and comparing it as is keeps the index in use (a CAST made this a scan).
            real = conn.execute("SELECT type FROM pragma_table_info('messages') WHERE name = 'timestamp'").fetchone()
            stamp = "timestamp" if real and str(real[0]).upper() == "REAL" else "CAST(timestamp AS REAL)"
            rows = conn.execute(
                f"SELECT content FROM messages WHERE session_id = ? AND role = 'assistant' AND {_shown(conn)} AND {stamp} >= ? "
                f"ORDER BY {stamp} DESC, id DESC LIMIT 400",
                (sid, since - 120),
            ).fetchall()
        finally:
            conn.close()
    except Exception:
        logger.debug("reply texts read failed", exc_info=True)
        return [], set()
    from .data import parse_message_content

    texts: list[str] = []
    files: set[str] = set()
    for row in rows:
        text, attachments = parse_message_content(row["content"])
        if key := _reply_key(text):
            texts.append(key)
        files.update(_file_key(a.get("path")) for a in attachments)
    return texts, files


def _file_key(path: Any) -> str:
    """The same file however a message spelled its path (slashes, case on Windows, a trailing "./")."""
    raw = str(path or "").strip()
    return raw if raw.startswith(("http://", "https://")) else os.path.normcase(os.path.normpath(raw))


def busy_line(text: str) -> bool:
    return bool(_BUSY.match(str(text or "")))


_CRON_DIVIDER = "\n-------------\n\n"
_CRON_FOOTER = '\n\nTo stop or manage this job, send me a new message (e.g. "stop reminder '


def unwrap_cron(text: str) -> tuple[str, dict[str, str] | None]:
    """Hermes wraps a scheduled job's answer (cron/scheduler_delivery.py, `cron.wrap_response`):

        Cronjob Response: <name>
        (job_id: <id>)
        -------------

        <the answer>

        To stop or manage this job, send me a new message (e.g. "stop reminder <name>").

    The app shows the routine's name in its own card header and a Manage link instead, so this returns the
    answer alone and the routine. Anything that doesn't have exactly this shape is returned unchanged."""
    if not text.startswith("Cronjob Response: "):
        return text, None
    divider = text.find(_CRON_DIVIDER)
    footer = text.rfind(_CRON_FOOTER)
    head = text[:divider] if divider > 0 else ""
    if divider < 0 or footer <= divider or "\n(job_id: " not in head:
        return text, None
    name_line, _, id_line = head.partition("\n")
    name = name_line[len("Cronjob Response: ") :].strip()
    job_id = id_line.strip().removeprefix("(job_id: ").removesuffix(")").strip()
    body = text[divider + len(_CRON_DIVIDER) : footer].strip()
    if not body:
        return text, None
    return body, {"name": name, "jobId": job_id, "profile": CHIEF_PROFILE}


# The chief's own profile: the gateway that posts these notices runs its jobs (routines.run_now / update take it).
CHIEF_PROFILE = "chief"

# How routines.relay wrote a bot's run before its rows carried the routine: "Routine: <name> (<bot>)", a divider, the
# answer. Those rows stay in the outbox for a month.
_RELAYED_HEAD = re.compile(r"^Routine: (?P<name>.+) \((?P<bot>[^()\n]+)\)\n-------------\n\n(?P<body>.+)$", re.S)
_RELAYED_FAILED = "This run didn't finish. Open Team & Routines to see what went wrong."


def _streak(value: Any) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1


def relayed_run(row: dict[str, Any], text: str) -> tuple[str, dict[str, str] | None, dict[str, Any] | None]:
    """A bot's routine run that routines.relay posted: (its answer, the routine {name, jobId, profile, bot}, the failure
    for a run that didn't finish), as unwrap_cron and unwrap_cron_failure read the chief's own. Anything else is
    (text, None, None)."""
    stored = row.get("routine")
    if isinstance(stored, dict) and stored.get("name"):
        routine = {k: str(stored.get(k) or "") for k in ("name", "jobId", "profile", "bot")}
        raw = row.get("failure")
        failure = None
        if isinstance(raw, dict):
            failure = {"error": str(raw.get("error") or "it didn't finish"), "streak": _streak(raw.get("streak")), "detail": str(raw.get("detail") or "")}
        return text, routine, failure
    found = _RELAYED_HEAD.match(text) if row.get("source") == "cron" else None
    if not found:
        return text, None, None
    body = found.group("body").strip()
    routine = {"name": found.group("name").strip(), "jobId": "", "profile": "", "bot": found.group("bot").strip()}
    failure = {"error": "it didn't finish", "streak": 1, "detail": body} if body == _RELAYED_FAILED else None
    return body, routine, failure


_CRON_FAILED = re.compile(r"^⚠️ Cron '(?P<name>.+?)' failed: (?P<rest>.+)$", re.S)
_CRON_JOB_ID = re.compile(r"`hermes cron (?:runs|run|edit|pause) (?P<id>[^`\s]+)`")
_CRON_STREAK = re.compile(r"This job has failed (?P<n>\d+) runs in a row")
# Where Hermes's own advice starts after the error (cron/scheduler_failure_copy.py): the app has buttons for it.
_CRON_ADVICE = re.compile(r"\.\s+(?=See the full run with|Check the script's output|Run log:|It will run again|[^.\n]*`hermes cron run )")


def unwrap_cron_failure(text: str) -> tuple[str, dict[str, str] | None, dict[str, Any] | None]:
    """Hermes announces a scheduled job that failed (cron/scheduler_failure_copy.py) as

        ⚠️ Cron '<name>' failed: <error>. See the full run with `hermes cron runs <id>` (…); run it again with
        `hermes cron run <id>`, edit it with …, or pause it with …

    sometimes followed by "This job has failed N runs in a row — worth a review. …" (cron/scheduler.py). The app
    shows the routine's name, the error and the streak in its own card, with Run again and Pause as buttons, so
    this returns the error alone, the routine and the failure (Hermes's full text kept as `detail`). Anything
    else is returned unchanged."""
    m = _CRON_FAILED.match(text.strip())
    if not m:
        return text, None, None
    rest = m.group("rest")
    # The error is the first sentence (Hermes's causes are short phrases); its advice, where recognised, ends it too.
    ends = [cut.start() for cut in (_CRON_ADVICE.search(rest),) if cut] + [i for i in (rest.find(". "), rest.find("\n")) if i >= 0]
    error = rest[: min(ends)] if ends else rest
    error = " ".join(error.split()).rstrip(".").strip() or "it didn't finish"
    job = _CRON_JOB_ID.search(text)
    streak = _CRON_STREAK.search(text)
    routine = {"name": m.group("name").strip(), "jobId": job.group("id") if job else "", "profile": CHIEF_PROFILE}
    return error, routine, {"error": error, "streak": int(streak.group("n")) if streak else 1, "detail": text.strip()}


# A turn that failed once Hermes's retries and fallbacks ran out (agent/turn_failure_copy.py): its leads, and the reset
# line Hermes appends when the provider says when a limit lifts (agent/turn_recovery.py::_stamp_limit_reset).
_TURN_LIMIT = re.compile(r"rate-limited every one of \d+ attempts|is rate-limiting requests right now|usage limit resets in|Limit resets at")
_TURN_DOWN = re.compile(
    r"reported it was overloaded on all \d+ attempts|returned a server error on all \d+ attempts|didn't respond in time on any of \d+ attempts|didn't answer after \d+ attempts"
)
_RESET_AT = re.compile(r"Limit resets at \d{1,2}:\d{2} \(in (?:(?P<h>\d+)h )?(?P<m>\d+)m\)")
_RESET_IN = re.compile(r"usage limit resets in ~(?P<n>\d+) ?(?P<unit>h|min)")
_PROVIDER_SAID = "Provider said:"


def turn_failure(text: str, at: float) -> dict[str, Any] | None:
    """A chat turn that failed after Hermes's retries, in the app's words: {code, resetsAt, detail}. `limit` is a
    usage or rate limit (with when it lifts, when the provider said: Hermes's "Limit resets at 15:00 (in 2h 05m)",
    counted from when the message came, or "resets in ~9h"); `down` is a provider that was busy or didn't answer.
    Hermes's full text stays as `detail`. Anything else is None."""
    body = str(text or "")
    if _PROVIDER_SAID not in body and "Limit resets at" not in body:
        return None
    if _TURN_LIMIT.search(body):
        code = "limit"
    elif _TURN_DOWN.search(body):
        code = "down"
    else:
        return None
    resets: float | None = None
    if m := _RESET_AT.search(body):
        resets = at + int(m.group("h") or 0) * 3600 + int(m.group("m")) * 60
    elif m := _RESET_IN.search(body):
        resets = at + int(m.group("n")) * (3600 if m.group("unit") == "h" else 60)
    return {"code": code, "resetsAt": resets, "detail": body.strip()}


# Hermes 0.23's notices that tell the owner to type a command (agent/turn_failure_copy.py content_policy_copy,
# gateway/session_ingress.py), which the app words its own way.
_REFUSAL = re.compile(r"\A[^\n]+?'s safety filter refused this request, so the model didn't answer\.")
_UNANSWERED = re.compile(r"\A⚠️ Hermes did not answer this message \([^)]*\): the conversation it was queued for moved")
# gateway/platforms/base_exec_approval.py, APPROVAL_TIMED_OUT_NOTICE: its advice is to edit config.yaml.
_APPROVAL_TIMED_OUT = re.compile(r"\A⌛ Approval timed out after (.+?) — the command was NOT run\.")


def plain_notice(text: str) -> tuple[str, dict[str, Any]]:
    """A notice in the app's words, and what marks it for the chat. A refusal is `refusal`: the message it answers
    stays in the chat, greyed (data.py, `refused`); the turn itself is out of the conversation, so the chat goes on."""
    if _REFUSAL.match(text):
        said = text.split(_PROVIDER_SAID, 1)[1].strip() if _PROVIDER_SAID in text else ""
        words = (
            "The model's safety filter refused that message, so it wasn't answered. It's been left out of this "
            "conversation, so you can keep going: ask something else, or put it another way."
        )
        return (f"{words}\n\nThe provider said: {said}" if said else words), {"refusal": True}
    if _UNANSWERED.match(text):
        return "Your message wasn't answered: the conversation it was waiting for moved on. Send it again to continue.", {}
    if timed_out := _APPROVAL_TIMED_OUT.match(text):
        return f"A command waited {timed_out.group(1)} for your OK and wasn't run. Ask again if you still want it.", {}
    return text, {}


_FAILED_TURN_FALLBACK = (
    "Your request was not processed. Send it again if you still want me to carry it out.",
    "This turn did not complete. Some actions may already have run; verify their effects before resending.",
)


# How Hermes 0.22.5 words a turn that ended without an answer (gateway/session_settlement_recovery.py,
# agent/turn_failure_copy.py): a stop or restart cut it off and it never runs again, or it didn't finish and some of
# its steps may already have run.
_CUT_OFF = ("Gateway restarting:", "Gateway shutting down:")
_UNFINISHED = ("This turn did not complete", "An automated delivery was interrupted")


def failed_turn_reason(content: str) -> str:
    """Why a failed-turn line says the turn ended: "restart", "partial", or "" (it wasn't answered)."""
    text = _norm(content)
    if text.startswith(_CUT_OFF):
        return "restart"
    if text.startswith(_UNFINISHED):
        return "partial"
    return ""


def failed_turn_boundary(role: str, content: str) -> bool:
    """Hermes's own closing line for a failed turn ("Your request was not processed…"): a marker, not a reply."""
    try:
        from agent.turn_failure_copy import untyped_failed_turn_display_kind

        return bool(untyped_failed_turn_display_kind(role, content))
    except Exception:
        return role == "assistant" and str(content or "").strip() in _FAILED_TURN_FALLBACK


_APPROVAL_HEADER_FALLBACK = "Hermes wants to run a command that needs your OK"
_approval_header: str | None = None


def approval_announcement(text: str) -> bool:
    """Hermes posts "⚠️ Hermes wants to run a command that needs your OK" with the command whenever it asks for
    an approval (gateway/platforms/base_exec_approval.py). The app shows the approval as its own sheet, so the
    announcement is never a notice. The words come from Hermes, with a copy here in case they move."""
    global _approval_header
    if _approval_header is None:
        try:
            from . import hermes_api

            _approval_header = str(hermes_api.get("gateway.platforms.base_exec_approval", "EA_HEADER_TEXT"))
        except Exception:
            _approval_header = _APPROVAL_HEADER_FALLBACK
    first = text.lstrip().split("\n", 1)[0]
    return _approval_header in first or _APPROVAL_HEADER_FALLBACK in first


def notices(session_key: str, since: float = 0.0, limit: int = 30, chat_id: str = "") -> list[dict[str, Any]]:
    """Gateway sends at or after `since` that aren't replies: newest `limit`, oldest first. With `chat_id`, only
    that thread's (the main chat also gets sends without a chat)."""
    from . import identity
    from .outbox import read_since

    rows = read_since(since)
    if chat_id:
        main = chat_id == identity.owner_id()
        rows = [r for r in rows if str(r.get("chat_id") or "") == chat_id or (main and not r.get("chat_id"))]
    rows = [r for r in rows if not busy_line(str(r.get("message") or "")) and _norm(str(r.get("message") or ""))]
    if not rows:
        return []
    replies, shown = _reply_texts(session_key, min(float(r.get("at") or 0) for r in rows))
    from .data import parse_message_content, remember_media_path

    out = []
    for row in rows:
        raw = str(row.get("message") or "")
        # The adapter sends a reply's attachments after its text as "MEDIA:<path>" lines (adapter._send_media).
        stripped, attachments = parse_message_content(raw) if "MEDIA:" in raw else (raw, [])
        text = _norm(stripped)
        key = _reply_key(stripped)
        attachments = [a for a in attachments if _file_key(a.get("path")) not in shown]
        # A long reply can reach the adapter in pieces: a piece of a reply is a reply too.
        if not attachments and (not key or any(key == reply or key in reply for reply in replies)):
            continue
        # The approval itself rides the transcript (its sheet); Hermes's announcement of it would show twice.
        if text and approval_announcement(stripped):
            continue
        for a in attachments:
            remember_media_path(str(a.get("path") or ""))
        # A bot's routine run the bridge relayed carries its routine; the chief's own come in Hermes's envelope
        # ("Cronjob Response: …"), and a failure inside the same envelope as an answer, or bare.
        body, routine, failure = relayed_run(row, stripped)
        if routine is None:
            body, routine = unwrap_cron(stripped)
            body, found, failure = unwrap_cron_failure(body)
            routine = routine or found
        body, marks = plain_notice(body) if not routine else (body, {})
        item: dict[str, Any] = {
            "id": str(row.get("id") or ""),
            "at": float(row.get("at") or 0),
            "text": body,
            # Hermes delivers a scheduled job's answer as "Cronjob Response: <name>"; the app's own relays say "cron".
            "source": "scheduled" if row.get("source") == "cron" or raw.startswith("Cronjob Response:") or failure else "notice",
        }
        item.update(marks)
        if routine:
            item["routine"] = routine
        if failure:
            item["failure"] = failure
        elif not routine and (turn := turn_failure(stripped, item["at"])):
            item["turnFailure"] = turn
        elif not routine and (paused := paused_conversation(stripped)):
            item["paused"] = paused
        if attachments:
            item["attachments"] = attachments
        out.append(item)
    return out[-limit:]


# ----------------------------------------------------------------------------- the reply as it's written

# Hermes streams a reply to a platform that opts in (adapter.supports_draft_streaming) as draft frames: the text
# so far, every `streaming.edit_interval` seconds or `buffer_threshold` characters. The adapter keeps the newest
# frame per chat here; the transcript carries it while the turn runs, and the final reply (a regular send) clears
# it. Hermes's cursor glyph (`streaming.cursor`, " ▉" by default) is stripped: the chat draws its own.
_drafts: dict[str, dict[str, Any]] = {}
_drafts_lock = threading.Lock()
_CURSOR = "▉"


def record_draft(chat_id: str, draft_id: int, text: str) -> None:
    # Hermes's consumer may open with a blank line after a tool step; the chat's row has its own spacing.
    shown = str(text or "").strip()
    while shown.endswith(_CURSOR):
        shown = shown[: -len(_CURSOR)].rstrip()
    with _drafts_lock:
        current = _drafts.get(chat_id)
        version = (current["v"] if current and current["id"] == int(draft_id) else 0) + 1
        _drafts[chat_id] = {"id": int(draft_id), "text": shown, "at": time.time(), "v": version}


def clear_draft(chat_id: str) -> None:
    with _drafts_lock:
        _drafts.pop(chat_id, None)


def draft(chat_id: str) -> dict[str, Any] | None:
    """The reply being written for this chat, or None: `{"id", "text", "at"}`."""
    with _drafts_lock:
        current = _drafts.get(chat_id)
        return {"id": current["id"], "text": current["text"], "at": current["at"]} if current and current["text"] else None


def draft_signature(chat_id: str) -> str:
    """What the dashboard last saw of the draft (it sends this back): a new frame wakes its long-poll."""
    with _drafts_lock:
        current = _drafts.get(chat_id)
        return f"{current['id']}:{current['v']}" if current and current["text"] else ""


# ----------------------------------------------------------------------------- background work

_LIVE = ("running", "stalling", "finalizing")


def background(session_key: str) -> list[dict[str, Any]]:
    """The chief's work still running in the background for this conversation: delegated tasks, which Hermes always
    runs asynchronously (the turn that started them ends at once and their results come back later as a new
    message). One entry per unit, with each task's goal, its current step in plain words and when it started."""
    if not session_key:
        return []
    try:
        from tools.async_delegation import list_async_delegations

        units = list_async_delegations()
    except Exception:
        logger.debug("background work unreadable", exc_info=True)
        return []
    live = _live_children()
    out: list[dict[str, Any]] = []
    for unit in units:
        status = str(unit.get("status") or "")
        if status not in _LIVE or str(unit.get("session_key") or "") != session_key:
            continue
        unit_id = str(unit.get("delegation_id") or "")
        goals = unit.get("goals") if isinstance(unit.get("goals"), list) else [unit.get("goal")]
        indexes = unit.get("task_indexes")
        positions = list(range(len(goals)))  # each task's index in the batch, which names its live log
        if isinstance(indexes, list):
            picked = [i for i in indexes if isinstance(i, int) and 0 <= i < len(goals)]
            if picked:
                goals, positions = [goals[i] for i in picked], picked
        activity = unit.get("children_activity") if isinstance(unit.get("children_activity"), list) else []
        tasks = []
        for i, goal in enumerate(goals):
            act = activity[i] if i < len(activity) and isinstance(activity[i], dict) else {}
            tool = str(act.get("current_tool") or "")
            step = "Wrapping up" if status == "finalizing" else step_label(tool, {}) if tool else "Thinking it over"
            if status == "stalling":
                step = "Quiet for a while"
            task: dict[str, Any] = {"goal": _goal_line(goal), "step": step}
            child = _child_for(live, unit_id, positions[i] if i < len(positions) else i)
            if child:
                # The helper itself, live: it can be watched, steered and stopped.
                task.update(id=child["id"], startedAt=child["startedAt"], toolCount=child["toolCount"], steer=child["steer"])
            tasks.append(task)
        out.append({"id": str(unit.get("delegation_id") or ""), "status": status, "since": float(unit.get("dispatched_at") or 0), "tasks": tasks})
    out.sort(key=lambda u: u["since"])
    return out


_LOG_NAME = re.compile(r"^task-(\d+)\.log$")
TAIL_BYTES = 16 * 1024


def _live_children() -> dict[tuple[str, int], dict[str, Any]]:
    """Hermes's running helpers (its delegate registry), by (the batch's delegation id, task index). The index comes
    from the helper's live log (`cache/delegation/live/<batch>/task-<n>.log`), the one place it is recorded."""
    try:
        from tools.delegate_tool_registry import _active_subagents, _active_subagents_lock
    except Exception:
        return {}
    with _active_subagents_lock:
        records = list(_active_subagents.values())
    out: dict[tuple[str, int], dict[str, Any]] = {}
    for r in records:
        path = str(getattr(r.get("agent"), "_live_transcript_path", "") or "")
        match = _LOG_NAME.match(Path(path).name) if path else None
        batch = str(r.get("delegation_id") or "")
        if not match or not batch or not r.get("subagent_id"):
            continue
        started = r.get("started_at")
        out[(batch, int(match.group(1)))] = {
            "id": str(r["subagent_id"]),
            "startedAt": float(started) if isinstance(started, (int, float)) else None,
            "toolCount": int(r.get("tool_count") or 0),
            "steer": bool(r.get("accepting_steer", False)),
            "log": path,
        }
    return out


def _child_for(live: dict[tuple[str, int], dict[str, Any]], unit_id: str, index: int) -> dict[str, Any] | None:
    """A unit is its batch (one unit) or `<batch>-<k>` (Hermes splits a batch into completion units)."""
    if not unit_id:
        return None
    found = live.get((unit_id, index))
    if found is None and re.fullmatch(r".+-\d+", unit_id):
        found = live.get((unit_id.rsplit("-", 1)[0], index))
    return found


def _owned_child(session_key: str, task_id: str) -> dict[str, Any]:
    """The live helper `task_id` if it works for this conversation, else HelperError: a chat can only see and
    control its own helpers."""
    task_id = str(task_id or "").strip()
    if not session_key or not task_id or len(task_id) > 128:
        raise HelperError("That helper isn't running any more.")
    live = {c["id"]: c for c in _live_children().values()}
    child = live.get(task_id)
    mine = any(t.get("id") == task_id for unit in background(session_key) for t in unit["tasks"])
    if child is None or not mine:
        raise HelperError("That helper isn't running any more.")
    return child


class HelperError(ValueError):
    pass


def helper_tail(session_key: str, task_id: str) -> dict[str, Any]:
    """The end of a helper's live log (Hermes redacts every line it writes there)."""
    child = _owned_child(session_key, task_id)
    path = Path(child["log"])
    if not _LOG_NAME.match(path.name) or path.parent.parent.name != "live" or not path.is_file():
        raise HelperError("This helper has no log to show.")
    with path.open("rb") as fh:
        size = fh.seek(0, 2)
        fh.seek(max(0, size - TAIL_BYTES))
        raw = fh.read()
    text = raw.decode("utf-8", errors="replace")
    if size > TAIL_BYTES:
        text = text.split("\n", 1)[1] if "\n" in text else ""  # drop the cut first line
    return {"ok": True, "id": child["id"], "text": text, "truncated": size > TAIL_BYTES, "toolCount": child["toolCount"]}


def helper_steer(session_key: str, task_id: str, text: str) -> dict[str, Any]:
    """Add a note to a running helper: it reads it after its current step (the step itself isn't cut)."""
    text = " ".join(str(text or "").split())
    if not text:
        raise HelperError("Write what the helper should know.")
    if len(text) > 2000:
        raise HelperError("Keep it short (up to 2,000 characters).")
    child = _owned_child(session_key, task_id)
    if not child["steer"]:
        raise HelperError("This helper is finishing and can't take notes now.")
    from tools.delegate_tool_registry import steer_subagent

    if not steer_subagent(child["id"], text):
        raise HelperError("The helper finished before it could read that.")
    return {"ok": True}


def helper_stop(session_key: str, task_id: str) -> dict[str, Any]:
    """Stop one helper after its current step; what it found so far still comes back to the chat."""
    child = _owned_child(session_key, task_id)
    from tools.delegate_tool_registry import interrupt_subagent

    if not interrupt_subagent(child["id"]):
        raise HelperError("The helper had already finished.")
    return {"ok": True}


def _goal_line(goal: Any) -> str:
    text = " ".join(str(goal or "").split())
    return text if len(text) <= 160 else text[:157].rstrip() + "…"


def background_signature(units: list[dict[str, Any]]) -> str:
    """What the dashboard last saw (it sends this back): a task starting, finishing or changing step wakes it."""
    return "|".join(f"{u['id']}:{u['status']}:" + ",".join(t["step"] for t in u["tasks"]) for u in units)


def notice_head() -> str:
    """The newest outbox id (a cheap "anything new?" for the long-poll: the outbox is read incrementally)."""
    from .outbox import head_id

    return head_id()


# ----------------------------------------------------------------------------- current step

_FRIENDLY = {
    "clarify": "Waiting for your answer",
    "todo_list": "Planning the steps",
    "memory": "Updating its memory",
    "session_search": "Searching past conversations",
    "web_search": "Searching the web",
    "web_extract": "Reading a web page",
    "terminal": "Running a command",
    "process_manage": "Checking a running command",
    "execute_code": "Running code",
    "delegate_task": "Handing work to a helper",
    "skills_list": "Looking through its skills",
    "skill_manage": "Updating a skill",
    "cronjob_manage": "Updating a schedule",
    "text_to_speech": "Preparing audio",
    "vision_analyze": "Looking at an image",
    "image_generate": "Making an image",
    "tool_search": "Looking up its tools",
    "tool_describe": "Looking up its tools",
    "fleet_roster": "Checking the team",
    "fleet_models": "Checking the available models",
    "fleet_mint": "Setting up a new specialist",
    "fleet_set_model": "Changing a specialist's model",
    "fleet_retire": "Retiring a specialist",
    "fleet_restore": "Restoring a specialist",
}
_FILE_READ = {"read_file", "search_files", "list_files"}
_FILE_WRITE = {"write_file", "patch", "edit_file"}


def _calls(tool_calls: Any) -> list[tuple[str, dict]]:
    """(name, arguments) of each call; a deferred call through `tool_call` counts as the tools it runs."""
    out: list[tuple[str, dict]] = []
    try:
        parsed = json.loads(tool_calls) if isinstance(tool_calls, str) else tool_calls
    except (TypeError, ValueError):
        return out
    for tc in parsed if isinstance(parsed, list) else []:
        if not isinstance(tc, dict):
            continue
        fn = subdict(tc, "function")
        name = str(tc.get("name") or fn.get("name") or "")
        raw = fn.get("arguments", tc.get("arguments"))
        try:
            args = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except (TypeError, ValueError):
            args = {}
        if name == "tool_call" and isinstance(args, dict):
            inner = sublist(args, "calls")
            for call in inner:
                if isinstance(call, dict) and call.get("name"):
                    out.append((str(call["name"]), subdict(call, "arguments")))
            if inner:
                continue
        out.append((name, args if isinstance(args, dict) else {}))
    return out


def _in_folder(path: str, folder: str) -> bool:
    if not path or not folder:
        return False
    try:
        return Path(path).resolve().is_relative_to(Path(folder).resolve())
    except (OSError, ValueError):
        return False


def step_label(name: str, args: dict, vault: str = "") -> str:
    """One step in plain words."""
    if name in _FILE_READ or name in _FILE_WRITE:
        path = str(args.get("path") or args.get("file_path") or args.get("directory") or "")
        brain = _in_folder(path, vault)
        if name in _FILE_WRITE:
            return "Writing to your Second Brain" if brain else "Writing a file"
        return "Reading your Second Brain" if brain else "Reading files"
    if name == "skill_view":
        skill = str(args.get("name") or "").strip()
        if skill in ("second-brain", "second-brain-writes") or skill.startswith("obsidian"):
            return "Reading your Second Brain rules"
        return f"Reading the {skill} skill" if skill else "Reading a skill"
    if name.startswith("kanban"):
        return "Updating the task board"
    if name.startswith("browser"):
        return "Using the browser"
    if name in _FRIENDLY:
        return _FRIENDLY[name]
    return f"Using {name.replace('_', ' ')}" if name else "Working"


# Live steps. Hermes tells a status-capable adapter about each tool as it starts (`set_status_text`,
# with a phrase built by `agent.display.build_status_phrase`); the turn's rows reach the database only
# when it ends. The phrase drops what the app wants to say ("is using fleet_roster", a file name
# without its folder), so the tool and arguments behind the next phrase are noted as it is built, on
# the same thread, and labelled here. Without that (a Hermes that builds phrases differently) the
# phrase itself is used, tidied.
_tls = threading.local()
_live_lock = threading.Lock()
_live: dict[str, list[tuple[float, str | None]]] = {}
_vault_cache: tuple[float, str] = (0.0, "")


def vault_path() -> str:
    """The Second Brain folder, cached briefly (step labels ask on every tool)."""
    global _vault_cache
    now = time.monotonic()
    if _vault_cache[0] and now - _vault_cache[0] < 30:
        return _vault_cache[1]
    try:
        from . import second_brain

        path = str(second_brain.status().get("path") or "")
    except Exception:
        path = ""
    _vault_cache = (now, path)
    return path


def install_status_capture() -> bool:
    """Note the tool behind each status phrase Hermes builds. Idempotent; False if Hermes lacks the hook."""
    try:
        import agent.display as display
    except Exception:
        return False
    current = getattr(display, "build_status_phrase", None)
    if current is None:
        return False
    if getattr(current, "_chief_capture", False):
        return True

    def build_status_phrase(tool_name, args, *rest, **kw):
        _tls.last = (str(tool_name or ""), args if isinstance(args, dict) else {})
        return current(tool_name, args, *rest, **kw)

    build_status_phrase._chief_capture = True  # type: ignore[attr-defined]
    display.build_status_phrase = build_status_phrase
    return True


def _tidy(phrase: str) -> str:
    text = str(phrase or "").strip().rstrip("…").rstrip(".").strip()
    if text.lower().startswith("is "):
        text = text[3:]
    return text[:1].upper() + text[1:] if text else "Working"


def record_status(chat_id: str, phrase: str | None) -> None:
    """A tool started (`phrase`) or finished (None) in this chat's running turn."""
    last = getattr(_tls, "last", None)
    _tls.last = None
    label = None
    if phrase:
        label = step_label(last[0], last[1], vault_path()) if last and last[0] else _tidy(phrase)
    with _live_lock:
        steps = _live.setdefault(str(chat_id or ""), [])
        steps.append((time.time(), label))
        del steps[:-80]


def live_steps(chat_id: str, since: float) -> list[tuple[float, str | None]]:
    with _live_lock:
        return [s for s in _live.get(str(chat_id or ""), []) if s[0] >= since]


def activity(session_key: str, generating: bool, vault: str = "", chat_id: str = "") -> dict[str, Any] | None:
    """While a turn runs: when it started, how many steps it has taken, and what it's doing now."""
    if not generating or not session_key:
        return None
    db_path = chief_home() / "state.db"
    if not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(db_path.absolute().as_uri() + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            sid = _message_session_id(conn, session_key)
            rows = conn.execute(
                "SELECT id, role, tool_calls, CAST(timestamp AS REAL) AS t FROM messages WHERE session_id = ? AND active = 1 ORDER BY id DESC LIMIT 60",
                (sid,),
            ).fetchall()
        finally:
            conn.close()
    except Exception:
        logger.debug("activity read failed", exc_info=True)
        return None
    turn: list[sqlite3.Row] = []
    for row in rows:  # newest first, back to the owner's message that started this turn
        if row["role"] == "user":
            since = float(row["t"] or 0)
            break
        turn.append(row)
    else:
        since = float(rows[-1]["t"] or 0) if rows else 0.0
    live = live_steps(chat_id, since) if chat_id else []
    if live:
        started = [label for _, label in live if label]
        newest = live[-1][1]
        return {"since": since, "steps": len(started), "label": newest or "Thinking it over"}
    steps = sum(len(_calls(r["tool_calls"])) for r in turn if r["role"] == "assistant")
    label = "Thinking"
    if turn:
        newest = turn[0]
        if newest["role"] == "assistant" and newest["tool_calls"]:
            calls = _calls(newest["tool_calls"])
            labels = list(dict.fromkeys(step_label(n, a, vault) for n, a in calls))
            label = labels[0] if len(labels) == 1 else (labels[0] + " and more" if labels else "Working")
        elif newest["role"] == "tool":
            label = "Thinking it over"
    return {"since": since, "steps": steps, "label": label}
