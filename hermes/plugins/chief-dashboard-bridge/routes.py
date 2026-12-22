"""Every route the bridge serves, in one table: method, path, body limit, whether the dashboard's proxy may
reach it, and the function that answers.

The dashboard proxy keeps its own allow-list (apps/web/lib/proxy-policy.ts); `hermes/tests/test_routes.py` fails
when the two disagree, so a route is never reachable by accident or missing by mistake. A handler returns a
JSON-able result (a dict, or `(dict, status)`), or None after writing the response itself (files, the event
stream). Routes marked `action` are logged as one line per user action (never with their bodies). A path with
`{id}` segments matches one id there (letters, digits, `_` and `-`); a `raw` route gets its body as bytes.
"""

from __future__ import annotations

import logging
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Callable

logger = logging.getLogger("chief-dashboard-bridge")

KB = 1024
MB = 1024 * KB
DEFAULT_BODY = 1 * MB
_ID_SEGMENT = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass
class Request:
    handler: Any  # the BaseHTTPRequestHandler answering this request
    path: str
    qs: dict
    body: dict = field(default_factory=dict)
    raw: bytes = b""

    def q(self, name: str, default: str = "") -> str:
        return str((self.qs.get(name) or [default])[0])

    def b(self, name: str, default: str = "") -> str:
        return str(self.body.get(name) or default)

    def seg(self, index: int) -> str:
        """One segment of the path ("/look/ada/pet": 1 is "look", 2 is "ada")."""
        parts = self.path.split("/")
        return parts[index] if index < len(parts) else ""


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    run: Callable[[Request], Any]
    limit: int = DEFAULT_BODY
    dashboard: bool = True
    action: bool = False
    prefix: bool = False
    raw: bool = False

    @property
    def templated(self) -> bool:
        return "{" in self.path

    def matches(self, method: str, path: str) -> bool:
        if method != self.method:
            return False
        if self.templated:
            want, got = self.path.split("/"), path.split("/")
            return len(want) == len(got) and all(_ID_SEGMENT.match(g) if w.startswith("{") else w == g for w, g in zip(want, got, strict=True))
        return path.startswith(self.path + "/") and path.count("/") == self.path.count("/") + 1 if self.prefix else path == self.path


def find(routes: list[Route], method: str, path: str) -> Route | None:
    for route in routes:
        if route.matches(method, path):
            return route
    return None


def build(bridge) -> list[Route]:
    """The table, bound to one BridgeServer."""
    from . import (
        app_look,
        connections,
        local_ai,
        data,
        fleet,
        hermes_api,
        identity,
        looks,
        media,
        persona,
        providers,
        push,
        report,
        routines,
        second_brain,
        speech_model,
        threads,
        usage,
        voice,
    )
    from . import abilities, tools_settings
    from . import settings as hermes_settings
    from .server import _about, _cc_push, _flag, _float_param, _guarded, _thread_body, _thread_param, byte_range, legacy_in_use

    def int_q(req: Request, name: str, default: int) -> int:
        try:
            return int(req.q(name, str(default)) or default)
        except ValueError:
            return default

    def profile(req: Request) -> str:
        return req.b("profile", "chief")

    # ------------------------------------------------------------------ raw responses

    def avatar(req: Request):
        blob = data.avatar_bytes(req.path.split("/")[-1])
        h = req.handler
        if not blob:
            h._reject(404, "no avatar")
            return None
        raw, mime = blob
        h.send_response(200)
        h.send_header("Content-Type", mime)
        h.send_header("Content-Length", str(len(raw)))
        h.send_header("Cache-Control", "private, max-age=60")
        h.end_headers()
        h.wfile.write(raw)
        return None

    def send_file(req: Request, path, mime: str, cache: str) -> None:
        """A small file in one piece, revalidated by its ETag (a new pet or photo shows at once)."""
        h = req.handler
        stat = path.stat()
        tag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
        if (h.headers.get("If-None-Match") or "") == tag:
            h.send_response(304)
            h.send_header("ETag", tag)
            h.send_header("Content-Length", "0")
            h.end_headers()
            return None
        raw = path.read_bytes()
        h.send_response(200)
        h.send_header("Content-Type", mime)
        h.send_header("Content-Length", str(len(raw)))
        h.send_header("Cache-Control", cache)
        h.send_header("ETag", tag)
        h.send_header("X-Content-Type-Options", "nosniff")
        h.end_headers()
        h.wfile.write(raw)
        return None

    def pet_sheet(req: Request):
        found = looks.pet_sheet(req.seg(2))
        if not found:
            req.handler._reject(404, "no pet")
            return None
        return send_file(req, found[0], found[1], "private, no-cache")

    def pet_thumb(req: Request):
        raw = looks.thumb(req.seg(3))
        h = req.handler
        if not raw:
            h._reject(404, "no thumbnail")
            return None
        h.send_response(200)
        h.send_header("Content-Type", "image/png")
        h.send_header("Content-Length", str(len(raw)))
        h.send_header("Cache-Control", "private, max-age=86400")
        h.send_header("X-Content-Type-Options", "nosniff")
        h.end_headers()
        h.wfile.write(raw)
        return None

    def file(req: Request):
        h = req.handler
        raw_path = req.q("path")
        bind = bridge.binding()
        data.warm_media_cache(bind.get("sessionKey") or "")
        allowed = data.file_is_allowed(raw_path)
        if not allowed:
            h._reject(404, "not found")
            return None
        resolved, mime = allowed
        if req.path == "/preview":
            resolved = media.preview_for(resolved)
            mime = "video/mp4" if resolved.suffix.lower() == ".mp4" else mime
        elif req.path == "/thumb":
            thumb = media.thumb_for(resolved) if mime.startswith("video/") else None
            if not thumb:
                h._reject(404, "no thumbnail")
                return None
            resolved, mime = thumb, "image/jpeg"
        size = resolved.stat().st_size
        start, end, partial = byte_range(h.headers.get("Range") or "", size)
        status = 206 if partial else 200
        length = (end - start + 1) if size else 0
        # Headers go out as Latin-1, so a name like "Gdańsk.png" goes as RFC 6266's UTF-8 form, with an ASCII fallback.
        ascii_name = resolved.name.encode("ascii", "replace").decode("ascii").replace('"', "").replace("\\", "_") or "file"
        utf8_name = urllib.parse.quote(resolved.name, safe="")
        h.send_response(status)
        h.send_header("Content-Type", mime)
        h.send_header("Content-Security-Policy", "sandbox; default-src 'none'; frame-ancestors 'none'")
        h.send_header("X-Content-Type-Options", "nosniff")
        h.send_header("Content-Length", str(length))
        h.send_header("Accept-Ranges", "bytes")
        disposition = "attachment" if mime in ("image/svg+xml", "application/octet-stream", "text/html") else "inline"
        h.send_header("Content-Disposition", f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{utf8_name}")
        h.send_header("Cache-Control", f"private, max-age={3600 if req.path == '/thumb' else 60}")
        if status == 206:
            h.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        h.end_headers()
        with resolved.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(65536, remaining))
                if not chunk:
                    break
                h.wfile.write(chunk)
                remaining -= len(chunk)
        return None

    def events(req: Request):
        req.handler._sse()
        return None

    def push_call(fn):
        def run(req: Request):
            try:
                return fn(req)
            except Exception as exc:
                logger.warning("phone alert action failed: %s", type(exc).__name__)
                return {"ok": False, "error": "Phone alerts didn't work. Try again."}, 500

        return run

    # ------------------------------------------------------------------ JSON routes

    def transcript(req: Request):
        return _guarded(
            lambda: bridge.live_transcript(
                max(0, int_q(req, "after", 0)),
                wait=max(0, int_q(req, "wait", 0)),
                gen=req.q("gen"),
                approval=req.q("approval")[:128],
                before=max(0, int_q(req, "before", 0)),
                clarify=(req.qs.get("clarify") or [None])[0],
                notice=(req.qs.get("notice") or [None])[0],
                notice_since=_float_param(req.qs, "nsince"),
                thread=_thread_param(req.qs),
                session=req.q("session")[:64],
                background=(req.qs.get("bg") or [None])[0],
                draft=(req.qs.get("draft") or [None])[0],
                choice=(req.qs.get("choice") or [None])[0],
                durable=max(0, int_q(req, "durable", 0)),
                conversation=req.q("conversation")[:64],
            )
        )

    def clarify(req: Request):
        answer = req.body.get("answer")
        if not isinstance(answer, (str, list)):
            return {"ok": False, "error": "Answer in words, or pick from the choices."}, 400
        return _guarded(lambda: bridge.answer_question(req.b("id")[:128], answer, _thread_body(req.body)))

    def routine_update(req: Request):
        b = req.body
        schedule, enabled = b.get("schedule"), b.get("enabled")
        return _guarded(
            lambda: routines.update(
                profile(req),
                req.b("id"),
                name=b.get("name") if isinstance(b.get("name"), str) else None,
                prompt=b.get("prompt") if isinstance(b.get("prompt"), str) else None,
                schedule=schedule if isinstance(schedule, dict) else None,
                thread=b.get("thread") if isinstance(b.get("thread"), str) else None,
                enabled=enabled if isinstance(enabled, bool) else None,
                pin=b.get("pin") if isinstance(b.get("pin"), bool) else None,
                alerts=b.get("alerts") if isinstance(b.get("alerts"), str) else None,
                catch_up=b.get("catchUp") if isinstance(b.get("catchUp"), bool) else None,
            )
        )

    def second_brain_routine(req: Request):
        enabled, at = req.body.get("enabled"), req.body.get("time")
        return _guarded(
            lambda: second_brain.set_routine(req.b("id"), enabled=enabled if isinstance(enabled, bool) else None, at=str(at) if isinstance(at, str) else None)
        )

    def push_subscribe(req: Request):
        sub = req.body.get("subscription")
        return _cc_push().upsert_subscription(sub if isinstance(sub, dict) else req.body)

    def push_test(req: Request):
        result = push.send(req.b("title", identity.assistant_name()), req.b("body", "Test push from Chief"), url="/", tag="test")
        sent = int(result.get("sent") or 0)
        if not sent:
            return {"ok": False, "sent": 0, "error": "No phone accepted the test. Check alerts on the device."}
        return {"ok": True, "sent": sent, "gone": int(result.get("gone") or 0)}

    def outbox_notify(req: Request):
        bridge.broadcast({"type": "cc_outbox", "at": time.time(), "id": req.body.get("id")})
        return {"ok": True}

    def retry_later(result: dict):
        """A send the chief couldn't take yet (still starting) answers 503: the dashboard queues it and retries."""
        return (result, 503) if isinstance(result, dict) and result.get("retry") else result

    def look_write(req: Request):
        if "face" not in req.body:
            return {"ok": False, "error": "Send a face (or null to reset)."}, 400
        return looks.call(lambda: looks.write_face(req.seg(2), req.body["face"], req.body.get("expected")))

    def fleet_vault(req: Request):
        if req.body.get("owner_confirmed") is not True:
            return {"ok": False, "error": "Changing a helper's Second Brain access requires the owner's confirmation."}, 403
        target = str(req.body.get("profile") or req.body.get("id") or "")
        return _guarded(lambda: fleet.role_packs.set_vault_access(target, req.b("level"), owner_confirmed=True))

    G, P = "GET", "POST"
    A = {"action": True}
    return [
        # Status and the chat
        Route(
            G,
            "/health",
            lambda r: {
                "ok": True,
                "gateway": True,
                "voice": True,
                "profile": "chief",
                "longpoll": True,
                "bridgeCapabilities": {"durableCursor": True, "sendReceipts": True, "scopedApprovals": data.approvals_available()},
                "hermes": hermes_api.check(),
                "legacy": legacy_in_use(),
            },
        ),
        Route(G, "/snapshot", lambda r: bridge.snapshot()),
        Route(G, "/events", events),
        Route(G, "/transcript", transcript),
        Route(G, "/approvals", lambda r: _guarded(lambda: bridge.approvals(_thread_param(r.qs)))),
        Route(
            P,
            "/send",
            lambda r: retry_later(
                bridge.send(r.b("text"), r.body["attachments"] if isinstance(r.body.get("attachments"), list) else [], r.b("client_id"), _thread_body(r.body))
            ),
            limit=80 * MB,
            **A,
        ),  # in step with lib/upload-limits.ts (55 MB of files is ~73 MB of base64 JSON)
        Route(P, "/stop", lambda r: bridge.control("stop", r.b("text"), _thread_body(r.body)), **A),
        Route(P, "/steer", lambda r: bridge.control("steer", r.b("text"), _thread_body(r.body)), **A),
        Route(P, "/retry", lambda r: bridge.control("retry", "", _thread_body(r.body)), **A),
        # The owner's last message and everything after it, taken back (Hermes's /undo): `message` is its stored row.
        Route(
            P,
            "/take-back",
            lambda r: _guarded(lambda: bridge.take_back(r.body["message"] if type(r.body.get("message")) is int else 0, _thread_body(r.body))),
            limit=4 * KB,
            **A,
        ),
        # A conversation Hermes paused after a restart cut a turn off: drop that turn and go on (Hermes's /discard).
        Route(P, "/discard", lambda r: bridge.control("discard", "", _thread_body(r.body)), **A),
        Route(P, "/model-reset", lambda r: bridge.control("model_reset", "", _thread_body(r.body)), **A),
        # One helper (a delegated task) at a time: its live log, a note, or stop (chat_state.helper_*).
        Route(G, "/background/tail", lambda r: bridge.helper("tail", r.q("task"), thread=_thread_param(r.qs))),
        Route(P, "/background/steer", lambda r: bridge.helper("steer", r.b("task"), r.b("text"), _thread_body(r.body)), limit=8 * KB, **A),
        Route(P, "/background/stop", lambda r: bridge.helper("stop", r.b("task"), thread=_thread_body(r.body)), limit=4 * KB, **A),
        Route(P, "/queue", lambda r: bridge.control("queue", r.b("text"), _thread_body(r.body)), **A),
        Route(P, "/clarify", clarify, **A),
        # A choice Hermes offered as buttons (a plan limit's model switch, /model, /reasoning): chat_state.choose.
        Route(P, "/choice", lambda r: _guarded(lambda: bridge.choose(r.b("id")[:64], r.b("value")[:400], _thread_body(r.body))), limit=8 * KB, **A),
        Route(
            P,
            "/approve",
            lambda r: _guarded(
                lambda: bridge.approve(
                    str(r.body.get("request_id") or r.body.get("requestId") or ""), r.b("choice").strip().lower(), _thread_body(r.body), r.b("reason")
                )
            ),
            **A,
        ),
        Route(P, "/outbox/notify", outbox_notify, dashboard=False),
        # Threads and routines
        Route(G, "/threads", lambda r: _guarded(bridge.thread_list)),
        Route(P, "/threads", lambda r: _guarded(lambda: threads.create(r.b("title"))), **A),
        Route(P, "/threads/rename", lambda r: _guarded(lambda: threads.rename(_thread_body(r.body), r.b("title"))), **A),
        Route(P, "/threads/archive", lambda r: _guarded(lambda: threads.archive(_thread_body(r.body), r.body.get("archived") is not False)), **A),
        Route(P, "/threads/fresh", lambda r: _guarded(lambda: bridge.fresh_start(_thread_body(r.body))), **A),
        Route(G, "/routines", lambda r: _guarded(routines.list_routines)),
        Route(
            P,
            "/routines",
            lambda r: _guarded(
                lambda: routines.create(
                    profile(r),
                    r.b("name"),
                    r.b("prompt"),
                    r.body["schedule"] if isinstance(r.body.get("schedule"), dict) else {},
                    _thread_body(r.body),
                    paused=r.body.get("paused") is True,
                    pin=r.body.get("pin") is True,
                    alerts="muted" if r.body.get("alerts") == "muted" else "on",
                    catch_up=r.body.get("catchUp") is not False,
                )
            ),
            **A,
        ),
        Route(P, "/routines/update", routine_update, **A),
        Route(P, "/routines/run", lambda r: _guarded(lambda: routines.run_now(profile(r), r.b("id"))), **A),
        Route(P, "/routines/stop", lambda r: _guarded(lambda: routines.stop(profile(r), r.b("id"))), **A),
        Route(P, "/routines/delete", lambda r: _guarded(lambda: routines.delete(profile(r), r.b("id"))), **A),
        # Files and pictures
        Route(G, "/file", file),
        Route(G, "/preview", file),
        Route(G, "/thumb", file),
        Route(G, "/profile", lambda r: data.profile_peek(r.path.split("/")[-1]), prefix=True),
        Route(G, "/avatar", avatar, prefix=True),
        # Voice
        Route(G, "/voice-config", lambda r: voice.voice_config()),
        Route(P, "/transcribe", lambda r: voice.transcribe(r.body), limit=voice.MAX_UPLOAD_BYTES * 2, **A),
        Route(P, "/speak", lambda r: voice.speak(r.b("text"), preview_voice_id=r.b("preview_voice_id")), **A),
        Route(G, "/voice/model", lambda r: _guarded(speech_model.status)),
        Route(P, "/voice/model/download", lambda r: _guarded(lambda: speech_model.download(r.b("id", speech_model.DEFAULT_MODEL))), **A),
        Route(P, "/voice/model/cancel", lambda r: _guarded(speech_model.cancel), **A),
        Route(P, "/voice/model/delete", lambda r: _guarded(lambda: speech_model.delete(r.b("id"))), **A),
        # Setup: models, keys, the Second Brain
        Route(G, "/setup/status", lambda r: {"ok": True, "contract": providers.CONTRACT, **providers.status()}),
        Route(G, "/setup/providers", lambda r: _guarded(lambda: providers.catalog(refresh=_flag(r.qs, "refresh")))),
        Route(G, "/setup/models", lambda r: _guarded(lambda: providers.provider_models(r.q("provider")))),
        Route(P, "/setup/key", lambda r: _guarded(lambda: providers.save_key(r.b("provider"), r.b("key"))), **A),
        Route(P, "/setup/key/remove", lambda r: _guarded(lambda: providers.remove_key(r.b("provider"))), **A),
        Route(
            P,
            "/setup/model",
            lambda r: _guarded(lambda: providers.choose_model(r.b("provider"), r.b("model"), confirm_expensive=r.body.get("confirm") is True)),
            **A,
        ),
        Route(P, "/setup/endpoint/check", lambda r: _guarded(lambda: providers.check_endpoint(r.b("base_url"), r.b("api_key"))), **A),
        Route(
            P,
            "/setup/endpoint/save",
            lambda r: _guarded(
                lambda: providers.save_endpoint(
                    r.b("name"), r.b("base_url"), r.b("model"), r.b("api_key"), make_default=r.body.get("make_default") is not False
                )
            ),
            **A,
        ),
        Route(P, "/setup/test", lambda r: _guarded(providers.test_message), **A),
        Route(P, "/report/draft", lambda r: _guarded(lambda: report.draft(r.b("message"), r.b("previous"), r.b("note"))), **A),
        Route(G, "/setup/second-brain", lambda r: _guarded(second_brain.status)),
        Route(
            P,
            "/setup/second-brain",
            lambda r: _guarded(
                lambda: second_brain.setup(
                    r.b("path"),
                    r.b("mode"),
                    fmt=r.body.get("format") or None,
                    routines_on=r.body.get("routines") if isinstance(r.body.get("routines"), bool) else None,
                )
            ),
            **A,
        ),
        Route(P, "/setup/second-brain/inspect", lambda r: _guarded(lambda: second_brain.inspect(r.b("path"), r.body.get("format") or None)), **A),
        Route(P, "/setup/soul/seed", lambda r: _guarded(second_brain.seed_soul), **A),
        Route(G, "/second-brain/routines", lambda r: _guarded(second_brain.routines)),
        Route(P, "/second-brain/routines", second_brain_routine, **A),
        # Identity, memory and the fleet
        Route(G, "/persona", lambda r: _guarded(lambda: persona.read_all(r.q("profile", "chief")))),
        Route(G, "/persona/soul/version", lambda r: _guarded(lambda: {"ok": True, **persona.read_version(r.q("profile", "chief"), r.q("id"))})),
        Route(P, "/persona/soul", lambda r: _guarded(lambda: persona.write_soul(profile(r), r.b("text"), r.b("base_hash"))), **A),
        Route(P, "/persona/soul/restore", lambda r: _guarded(lambda: persona.restore_version(profile(r), r.b("id"), r.b("base_hash"))), **A),
        Route(
            P,
            "/persona/memory",
            lambda r: _guarded(lambda: persona.edit_memory(profile(r), r.b("target"), r.body["ops"] if isinstance(r.body.get("ops"), list) else [])),
            **A,
        ),
        Route(
            P,
            "/profile/rename",
            lambda r: _guarded(lambda: persona.rename(profile(r), r.b("name"), r.b("role"), update_soul=r.body.get("update_soul") is not False)),
            **A,
        ),
        # Bot looks: faces, photos, portraits and pets (looks.py)
        Route(G, "/look/{id}", lambda r: looks.call(lambda: looks.get_look(r.seg(2)))),
        Route(P, "/look/{id}", look_write, limit=64 * KB, **A),
        Route("PUT", "/look/{id}/avatar", lambda r: looks.call(lambda: looks.save_avatar(r.seg(2), r.raw)), limit=looks.AVATAR_MAX, raw=True, **A),
        Route(P, "/look/{id}/portrait", lambda r: looks.call(lambda: looks.portrait(r.seg(2), r.b("prompt"))), limit=4 * KB, **A),
        Route(P, "/look/{id}/pet", lambda r: looks.call(lambda: looks.set_pet(r.seg(2), r.body.get("slug"))), limit=4 * KB, **A),
        Route(G, "/pet/{id}/sheet", pet_sheet),
        Route(G, "/pets/catalog", lambda r: looks.call(looks.catalog)),
        Route(G, "/pets/thumb/{id}", pet_thumb),
        # The app's look: accent and light/dark/system, for every window (app_look.py)
        Route(G, "/app-look", lambda r: app_look.get()),
        Route(
            P,
            "/app-look",
            lambda r: app_look.call(
                lambda: app_look.undo()
                if r.body.get("undo") is True
                else app_look.reset()
                if r.body.get("reset") is True
                else app_look.set_look(
                    r.body.get("accent") if isinstance(r.body.get("accent"), str) else None,
                    r.body.get("mode") if isinstance(r.body.get("mode"), str) else None,
                )
            ),
            limit=4 * KB,
            **A,
        ),
        # Local models: Hermes's managed llama.cpp runtime (local_ai.py)
        Route(G, "/local-models", lambda r: local_ai.call(local_ai.status)),
        Route(G, "/local-models/catalog", lambda r: local_ai.call(local_ai.catalog)),
        Route(G, "/local-models/job/{id}", lambda r: local_ai.call(lambda: local_ai.job(r.seg(3)))),
        Route(P, "/local-models/folder", lambda r: local_ai.call(lambda: local_ai.set_folder(r.b("path"))), limit=4 * KB, **A),
        Route(P, "/local-models/engine", lambda r: local_ai.call(local_ai.install_engine), limit=4 * KB, **A),
        Route(P, "/local-models/quickstart", lambda r: local_ai.call(lambda: local_ai.quickstart(r.b("model"))), limit=4 * KB, **A),
        Route(P, "/local-models/download", lambda r: local_ai.call(lambda: local_ai.download(r.b("model"))), limit=4 * KB, **A),
        Route(P, "/local-models/pause", lambda r: local_ai.call(lambda: local_ai.pause(r.b("job"))), limit=4 * KB, **A),
        Route(P, "/local-models/resume", lambda r: local_ai.call(lambda: local_ai.resume(r.b("job"))), limit=4 * KB, **A),
        Route(P, "/local-models/remove", lambda r: local_ai.call(lambda: local_ai.remove(r.b("model"))), limit=4 * KB, **A),
        # For the chief only: a bot's model is set from its own Models picker (fleet/model).
        Route(P, "/local-models/activate", lambda r: local_ai.call(lambda: local_ai.activate(r.b("model"))), limit=4 * KB, **A),
        Route(P, "/local-models/server", lambda r: local_ai.call(lambda: local_ai.server(r.b("action"))), limit=4 * KB, **A),
        # Connections: email, calendars, documents and work tools (connections.py)
        Route(G, "/connections", lambda r: connections.call(lambda: connections.overview(refresh=_flag(r.qs, "refresh")))),
        Route(
            P,
            "/connections/connect",
            lambda r: connections.call(
                lambda: connections.connect(
                    r.b("service"), r.b("backend"), r.body.get("env") if isinstance(r.body.get("env"), dict) else None, r.b("name"), r.b("account")
                )
            ),
            limit=16 * KB,
            **A,
        ),
        Route(G, "/connections/op/{id}", lambda r: connections.call(lambda: connections.op_status(r.seg(3)))),
        Route(P, "/connections/cancel", lambda r: connections.call(lambda: connections.op_cancel(r.b("op"))), limit=4 * KB, **A),
        Route(P, "/connections/disconnect", lambda r: connections.call(lambda: connections.disconnect(r.b("service"))), limit=4 * KB, **A),
        Route(
            P,
            "/connections/account/rename",
            lambda r: connections.call(lambda: connections.rename_account(r.b("service"), r.b("account"), r.b("name"))),
            limit=4 * KB,
            **A,
        ),
        Route(
            P,
            "/connections/account/remove",
            lambda r: connections.call(lambda: connections.remove_account(r.b("service"), r.b("account"))),
            limit=4 * KB,
            **A,
        ),
        Route(P, "/connections/nous/start", lambda r: connections.call(connections.nous_start), limit=4 * KB, **A),
        Route(G, "/connections/nous/{id}", lambda r: connections.call(lambda: connections.nous_poll(r.seg(3)))),
        Route(P, "/connections/nous/cancel", lambda r: connections.call(lambda: connections.nous_cancel(r.b("session"))), limit=4 * KB, **A),
        Route(P, "/connections/nous/signout", lambda r: connections.call(connections.nous_sign_out), limit=4 * KB, **A),
        Route(G, "/fleet", lambda r: _guarded(fleet.roster)),
        Route(G, "/fleet/models", lambda r: _guarded(lambda: fleet.models(refresh=_flag(r.qs, "refresh")))),
        Route(G, "/fleet/models/all", lambda r: _guarded(lambda: fleet.all_models(r.q("provider"), refresh=_flag(r.qs, "refresh")))),
        Route(
            P,
            "/fleet/model",
            lambda r: _guarded(
                lambda: fleet.set_model(profile(r), r.b("provider"), r.b("model"), confirm_expensive=r.body.get("confirm") is True, confirm_id=r.b("confirmId"))
            ),
            **A,
        ),
        Route(G, "/fleet/effort", lambda r: _guarded(lambda: fleet.effort(r.q("profile", "chief")))),
        Route(P, "/fleet/effort", lambda r: _guarded(lambda: fleet.set_effort(profile(r), r.b("effort"))), limit=4 * KB, **A),
        # The model a profile's background helpers use (Hermes's delegation.provider / delegation.model).
        Route(G, "/fleet/helpers", lambda r: _guarded(lambda: fleet.helpers(r.q("profile", "chief")))),
        Route(
            P,
            "/fleet/helpers",
            lambda r: _guarded(
                lambda: fleet.set_helpers(profile(r), r.b("provider"), r.b("model"), confirm=r.body.get("confirm") is True, confirm_id=r.b("confirmId"))
            ),
            limit=4 * KB,
            **A,
        ),
        # The chief's backup model (Hermes's fallback_providers): who answers when its own model can't.
        Route(G, "/fleet/backup", lambda r: _guarded(providers.backup)),
        Route(P, "/fleet/backup", lambda r: _guarded(lambda: fleet.set_backup(r.b("provider"), r.b("model"))), limit=4 * KB, **A),
        Route(
            P,
            "/fleet/favorite",
            lambda r: _guarded(lambda: providers.set_favorite(r.b("provider"), r.b("model"), r.body.get("on") is not False)),
            limit=4 * KB,
            **A,
        ),
        # The dashboard asks the owner before calling this; the request itself is the go-ahead.
        Route(P, "/fleet/retire", lambda r: _guarded(lambda: fleet.retire(r.b("profile"), owner_confirmed=True)), **A),
        Route(P, "/fleet/restore", lambda r: _guarded(lambda: fleet.restore(r.b("archive_id"))), **A),
        Route(P, "/fleet/archive/remove", lambda r: _guarded(lambda: fleet.remove_archive(r.b("archive_id"))), **A),
        # A role-pack helper's drawer: add back a tool its role left out (or leave it out again); approvals don't change.
        Route(
            P,
            "/fleet/tools",
            lambda r: _guarded(lambda: fleet.role_packs.set_tool(profile(r), r.b("toolset"), r.body.get("on") is True)),
            limit=4 * KB,
            **A,
        ),
        # A role-pack helper's drawer (or post-Second-Brain-setup confirmation): change Second Brain access (owner-confirmed only).
        Route(P, "/fleet/vault", fleet_vault, limit=4 * KB, **A),
        # An existing helper opts in to the app's mail and routine guards in its own runs (worker mode).
        Route(P, "/fleet/guards", lambda r: _guarded(lambda: fleet.role_packs.turn_on_guards(profile(r))), limit=4 * KB, **A),
        # Usage, settings, about
        Route(G, "/usage", lambda r: _guarded(lambda: usage.summary(r.q("period", "month")))),
        Route(P, "/usage/budget", lambda r: _guarded(lambda: usage.set_budget(r.body.get("monthly"))), **A),
        Route(G, "/settings", lambda r: hermes_settings.get_settings()),
        Route("PATCH", "/settings", lambda r: hermes_settings.patch_settings(r.body), limit=64 * KB, **A),
        Route(G, "/tools", lambda r: tools_settings.get_tools()),
        Route("PATCH", "/tools", lambda r: tools_settings.patch_tools(r.body), limit=64 * KB, **A),
        Route(P, "/tools/test", lambda r: tools_settings.test_tool(r.body), limit=4 * KB, **A),
        # What the chief can do: the switches, and downloading the program one of them needs.
        Route(G, "/tools/abilities", lambda r: abilities.guarded(abilities.get_abilities)),
        Route(P, "/tools/ability", lambda r: abilities.guarded(lambda: abilities.set_ability(r.b("id"), r.body.get("on") is True)), limit=4 * KB, **A),
        Route(G, "/tools/setup", lambda r: abilities.setup_status()),
        Route(P, "/tools/setup", lambda r: abilities.guarded(lambda: abilities.start_setup(r.b("id"))), limit=4 * KB, **A),
        Route(G, "/about", lambda r: _about()),
        # Phone alerts
        Route(G, "/push/vapidPublicKey", push_call(lambda r: _cc_push().public_status())),
        Route(P, "/push/vapidPublicKey", push_call(lambda r: _cc_push().public_status(create=True)), **A),
        Route(G, "/push/subscriptions", push_call(lambda r: {"ok": True, "count": len(_cc_push().load_subs())})),
        Route(P, "/push/subscribe", push_call(push_subscribe)),
        Route(P, "/push/unsubscribe", push_call(lambda r: _cc_push().remove_subscription(r.b("endpoint")))),
        Route(P, "/push/test", push_call(push_test)),
    ]
