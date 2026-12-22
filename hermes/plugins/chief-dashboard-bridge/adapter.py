"""Command Center platform adapter — first-class Hermes front door for ChiefDashboard.

Owns session identity, busy/typing (_active_sessions), outbound send (outbox + SSE),
and cron delivery via standalone_sender_fn. Dual-runs beside Discord until Phase 3.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime
from typing import Any
from collections.abc import Callable

from gateway.config import Platform, PlatformConfig
from gateway.platforms._shared import get_scoped_secret, seed_extra_from_env
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.event import MessageEvent, MessageType

from . import changes
from . import identity
from .outbox import _outbox_path, append_outbox, read_outbox  # noqa: F401 (re-exported: the bridge reads them here)

logger = logging.getLogger("command-center-platform")

_ADAPTER_REF: CommandCenterAdapter | None = None
_ADAPTER_LOCK = threading.Lock()


def get_adapter() -> CommandCenterAdapter | None:
    return _ADAPTER_REF


def _set_adapter(adapter: CommandCenterAdapter | None) -> None:
    global _ADAPTER_REF
    with _ADAPTER_LOCK:
        _ADAPTER_REF = adapter


def _truthy(val: str | None, default: bool = True) -> bool:
    if val is None or str(val).strip() == "":
        return default
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def _notify_phone(message: str, chat_id: str = "") -> None:
    """Best-effort Web Push of a reply, queued off the event loop (see push.py); it opens the reply's thread."""
    try:
        from . import push
        from .threads import thread_of

        push.notify_reply(message or "", thread=thread_of(chat_id))
    except Exception:
        logger.debug("web push skipped", exc_info=True)


class CommandCenterAdapter(BasePlatformAdapter):
    """Loopback messaging platform for the Chief Command Center PWA."""

    # Hermes then reports each tool as it starts (set_status_text): the chat's live step line.
    supports_status_text = True

    def __init__(self, config: PlatformConfig):
        super().__init__(config, Platform("command_center"))
        self._loop: asyncio.AbstractEventLoop | None = None
        self._broadcast: Callable[[dict], None] | None = None
        self.chat_id = identity.owner_id()
        try:
            from .chat_state import install_status_capture

            install_status_capture()
        except Exception:
            logger.debug("status capture not installed", exc_info=True)

    def set_broadcast(self, fn: Callable[[dict], None]) -> None:
        self._broadcast = fn

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        if getattr(self, "_owner_profile", None) not in (None, "", "chief"):
            return False
        self._loop = asyncio.get_running_loop()
        _set_adapter(self)
        self._mark_connected()
        logger.info("command_center platform connected (home=%s)", self.chat_id)
        return True

    async def disconnect(self) -> None:
        self._loop = None
        self._mark_disconnected()
        if get_adapter() is self:
            _set_adapter(None)
        logger.info("command_center platform disconnected")

    # The authenticated approval sheet renders the entire command as scrollable text.
    # A short preview budget would also send long commands into chat and phone alerts.
    _EA_CMD_BUDGET = 2**31 - 1

    async def send_exec_approval(
        self,
        chat_id: str,
        command: str,
        session_key: str,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
        allow_permanent: bool = True,
        allow_session: bool = True,
        smart_denied: bool = False,
        request_id: str | None = None,
    ) -> SendResult:
        # Hermes lifts the deny-only mark *before* invoking the renderer. Check
        # ownership before that transition as well as when presenting the card.
        if not request_id or not session_key or self.session_key_for_chat(chat_id) != session_key:
            return SendResult(success=False, error="Approval is not attached to this chat")
        return await super().send_exec_approval(
            chat_id,
            command,
            session_key,
            description=description,
            metadata=metadata,
            allow_permanent=allow_permanent,
            allow_session=allow_session,
            smart_denied=smart_denied,
            request_id=request_id,
        )

    async def _send_exec_approval_prompt(self, prompt: Any) -> SendResult:
        """Use Hermes's native card lifecycle for our existing transcript approval sheet.

        The base renderer keeps the request deny-only until the full command fits.
        Resolution still checks the request, session, offered choice and actor in Hermes.
        Never send the command to the outbox, event stream or notification service.
        """
        if not prompt.request_id or not prompt.session_key or self.session_key_for_chat(prompt.chat_id) != prompt.session_key:
            return SendResult(success=False, error="Approval is not attached to this chat")
        changes.bump("approval")
        return SendResult(success=True, message_id=f"approval-{prompt.request_id}")

    # The reply as it's written. With `streaming.enabled` on, Hermes's stream consumer asks whether this chat takes
    # draft frames and then calls send_draft with the text so far (gateway/stream_consumer_transport.py); the final
    # reply still arrives through send(). The draft stays until the turn ends (the bridge clears it then): clearing
    # it at the final send showed "thinking" again for the moment before the stored row lands. A frame is never
    # refused: a refusal would make Hermes fall back to sending partial messages for real.
    def supports_draft_streaming(self, chat_type: str | None = None, metadata: dict[str, Any] | None = None, chat_id: str | None = None) -> bool:
        if not self._draft_probed:
            self._draft_probed = True
            logger.info("command_center: replies stream as drafts (Hermes asked; streaming is on)")
        return True

    _draft_probed = False

    async def send_draft(self, chat_id: str, draft_id: int, content: str, metadata: dict[str, Any] | None = None) -> SendResult:
        try:
            from .chat_state import record_draft

            record_draft(chat_id or self.chat_id, draft_id, content or "")
            changes.bump("draft")
            logger.debug("draft frame %s: %d chars", draft_id, len(content or ""))
        except Exception:
            logger.debug("draft frame dropped", exc_info=True)
        return SendResult(success=True, message_id=f"draft-{draft_id}")

    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SendResult:
        mid = append_outbox(chat_id or self.chat_id, content or "", source="send")
        # Hermes's busy lines feed the chat's step line or say what the app already shows; they never ping the phone.
        # A paused conversation does, in the app's words (Hermes's tells the owner to type a command).
        from .chat_state import busy_line, paused_conversation

        if paused := paused_conversation(content or ""):
            name = identity.assistant_name()
            _notify_phone(
                f"{name}'s last reply was cut off when it stopped. Open the chat to continue."
                if paused["lostTurn"]
                else f"This chat with {name} is paused. Open it to start fresh.",
                chat_id or self.chat_id,
            )
        elif not busy_line(content or ""):
            _notify_phone(content or "", chat_id or self.chat_id)
        if self._broadcast:
            try:
                self._broadcast(
                    {
                        "type": "cc_outbox",
                        "at": time.time(),
                        "id": mid,
                        "chat_id": chat_id or self.chat_id,
                        "preview": (content or "")[:160],
                    }
                )
            except Exception:
                logger.debug("cc broadcast failed", exc_info=True)
        return SendResult(success=True, message_id=mid)

    # Hermes's quick-choice buttons (0.22.5: after a plan limit, the plan's model to switch to; also /model,
    # /reasoning and /fast). The chat shows the newest offer as a card; a tap calls Hermes back with the choice
    # (chat_state.choose) and posts what it answers. Without this, Hermes sends one line naming a typed command.
    async def send_choice_picker(
        self,
        chat_id: str,
        title: str,
        choices: list,
        session_key: str,
        on_choice_selected: Any,
        metadata: dict[str, Any] | None = None,
    ) -> SendResult:
        from .chat_state import record_choice

        items = [
            {"value": str(c.get("value") or ""), "label": str(c.get("label") or c.get("value") or ""), "current": bool(c.get("is_current"))}
            for c in (choices or [])
            if isinstance(c, dict) and str(c.get("value") or "")
        ][:40]
        if not items:
            return SendResult(success=False, error="No choices")
        chat = chat_id or self.chat_id
        cid = record_choice(chat, str(title or ""), items, lambda value: on_choice_selected(chat_id, value), asyncio.get_running_loop())
        changes.bump("choice")
        return SendResult(success=True, message_id=f"choice-{cid}")

    # Hermes hands a reply's attachments to the platform one by one after its text. The chat shows a file from
    # a "MEDIA:<path>" line, so each one is sent as that line (the base class's default is a "Couldn't deliver
    # the image attachment" warning). One the reply already showed is hidden again by chat_state.notices.
    async def _send_media(self, chat_id: str, path: str, caption: str | None, metadata: dict[str, Any] | None) -> SendResult:
        from .data import remember_media_path

        remember_media_path(path)
        line = f"MEDIA:{path}"
        return await self.send(chat_id, f"{caption}\n{line}" if caption else line, metadata=metadata)

    async def send_image_file(
        self, chat_id: str, image_path: str, caption: str | None = None, reply_to: str | None = None, metadata: dict[str, Any] | None = None, **kwargs
    ) -> SendResult:
        return await self._send_media(chat_id, image_path, caption, metadata)

    # Hermes 0.23 hands a streamed reply's linked images (its markdown image tags) over after the text. The reply's row
    # in the chat already has them, and the base class would post each address again as a message and a phone alert.
    async def send_image(
        self, chat_id: str, image_url: str, caption: str | None = None, reply_to: str | None = None, metadata: dict[str, Any] | None = None, **kwargs
    ) -> SendResult:
        return SendResult(success=True, message_id=f"image-{time.time_ns()}")

    async def send_animation(
        self, chat_id: str, animation_url: str, caption: str | None = None, reply_to: str | None = None, metadata: dict[str, Any] | None = None, **kwargs
    ) -> SendResult:
        return SendResult(success=True, message_id=f"image-{time.time_ns()}")

    async def send_document(
        self,
        chat_id: str,
        file_path: str,
        caption: str | None = None,
        file_name: str | None = None,
        reply_to: str | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs,
    ) -> SendResult:
        return await self._send_media(chat_id, file_path, caption, metadata)

    async def send_video(
        self, chat_id: str, video_path: str, caption: str | None = None, reply_to: str | None = None, metadata: dict[str, Any] | None = None, **kwargs
    ) -> SendResult:
        return await self._send_media(chat_id, video_path, caption, metadata)

    async def send_voice(
        self, chat_id: str, audio_path: str, caption: str | None = None, reply_to: str | None = None, metadata: dict[str, Any] | None = None, **kwargs
    ) -> SendResult:
        return await self._send_media(chat_id, audio_path, caption, metadata)

    async def send_clarify(
        self,
        chat_id: str,
        question: str,
        choices: list | None,
        clarify_id: str,
        session_key: str,
        metadata: dict[str, Any] | None = None,
    ) -> SendResult:
        """The chief's question as a card in the chat (the bridge reads it from Hermes's clarify registry
        with the transcript). Typing in the chat answers it too, as with Hermes's text fallback."""
        from . import threads
        from .chat_state import _clarify_module

        chat = chat_id or self.chat_id
        if session_key != self.session_key_for_chat(chat):
            return SendResult(success=False, error="Unknown conversation")
        cg = _clarify_module()
        if cg is None:
            return SendResult(success=False, error="Question unavailable")
        cg.mark_awaiting_text(clarify_id)
        try:
            from . import push

            push.notify_question(question or "", clarify_id, threads.thread_of(chat))
        except Exception:
            logger.debug("question push skipped", exc_info=True)
        if self._broadcast:
            try:
                self._broadcast({"type": "cc_clarify", "at": time.time(), "id": clarify_id})
            except Exception:
                logger.debug("cc broadcast failed", exc_info=True)
        changes.bump("clarify")
        return SendResult(success=True, message_id=f"clarify-{clarify_id}")

    async def retire_clarify_card(self, clarify_id: str, notice: str = "") -> None:
        """The question ended without an answer (timed out, superseded): the card goes on the next poll."""
        if self._broadcast:
            try:
                self._broadcast({"type": "cc_clarify", "at": time.time(), "id": clarify_id, "retired": True})
            except Exception:
                pass
        changes.bump("clarify")

    def set_status_text(self, chat_id: str, text: str | None) -> None:
        super().set_status_text(chat_id, text)
        try:
            from .chat_state import record_status

            record_status(chat_id, text)
        except Exception:
            logger.debug("live step record failed", exc_info=True)
        changes.bump("status")

    async def send_typing(self, chat_id: str, metadata=None) -> None:
        if self._broadcast:
            try:
                self._broadcast({"type": "cc_typing", "at": time.time(), "chat_id": chat_id})
            except Exception:
                pass

    async def get_chat_info(self, chat_id: str):
        return {"name": chat_id or self.chat_id, "type": "dm"}

    def queue_user_text(self, text: str, media: list | None = None, message_type: str = "text", chat_id: str | None = None) -> bool:
        """Accept a user turn onto the gateway loop and return without waiting for the model. `chat_id` picks the
        thread (each thread is its own chat, so Hermes gives it its own session); default: the main chat."""
        chat = chat_id or self.chat_id
        text = (text or "").strip()
        files = [item for item in (media or []) if isinstance(item, dict) and item.get("path")]
        if not text and not files:
            return False
        loop = self._loop
        if loop is None or not loop.is_running() or not getattr(self, "_message_handler", None):
            logger.warning("command_center: no running loop for inbound")
            return False
        kind = {
            "photo": MessageType.PHOTO,
            "video": MessageType.VIDEO,
            "audio": MessageType.AUDIO,
            "document": MessageType.DOCUMENT,
        }.get(message_type, MessageType.DOCUMENT if files else MessageType.TEXT)

        expected = self.session_key_for_chat(chat)
        if not expected or self.chat_id != identity.owner_id():
            return False

        async def _run() -> bool:
            if self._loop is not loop or not self._message_handler:
                return False
            source = self._chat_source(chat)
            extras = {}
            if "media_text_inlined" in inspect.signature(MessageEvent).parameters:
                extras["media_text_inlined"] = [bool(item.get("inlined")) for item in files]
            event = MessageEvent(
                text=text,
                message_type=kind,
                source=source,
                user_id=self.chat_id,
                user_name=identity.owner_label(),
                message_id=uuid.uuid4().hex[:16],
                timestamp=datetime.now(),
                media_urls=[str(item["path"]) for item in files],
                media_types=[str(item.get("mime") or "application/octet-stream") for item in files],
                **extras,
            )
            if hasattr(event, "media_filenames"):
                event.media_filenames = [str(item.get("name") or "") for item in files]
            # Native admission refuses arbitrary metadata (including the internal
            # plugin-only gateway_session_key). Verify the derived key locally.
            if getattr(source, "profile_route_rejected", False):
                return False
            if hasattr(self, "_event_session_key") and self._event_session_key(event) != expected:
                return False
            authorized = getattr(self, "_is_sender_authorized", None)
            if callable(authorized) and authorized(self.chat_id, "dm", chat) is False:
                return False
            busy = expected in self._active_sessions
            await self.handle_message(event)
            if busy and text.casefold() == "/stop" and getattr(self, "_authorization_check", None) is not None and hasattr(event, "_interrupt_accepted"):
                return event._interrupt_accepted is True
            # Busy slash commands, prompt replies and debounce can finish inline
            # without setting the admission receipt. Older adapters lack it.
            return busy or getattr(event, "_gateway_accepted", True)

        # Called by the HTTP worker, never the gateway loop. Admission is short:
        # handle_message schedules the model in the background. A timeout is
        # indeterminate, so do not cancel or automatically dispatch a second copy.
        return asyncio.run_coroutine_threadsafe(_run(), loop).result(timeout=8)

    def submit_user_text(self, text: str) -> bool:
        """Thread-safe inbound from the HTTP bridge. Does not wait for DeepSeek."""
        return self.queue_user_text(text)

    def _chat_source(self, chat: str):
        return self.build_source(chat_id=chat, chat_name=identity.owner_label(), chat_type="dm", user_id=self.chat_id, user_name=identity.owner_label())

    def session_key_for_home(self) -> str:
        return self.session_key_for_chat(self.chat_id)

    def session_key_for_chat(self, chat: str) -> str:
        from . import data, threads

        if (
            self.chat_id != identity.owner_id()
            or chat != threads.chat_id(threads.thread_of(chat))
            or getattr(self, "_owner_profile", None) not in (None, "", "chief")
        ):
            return ""
        keys = data.command_center_keys(chat)
        derive: Callable[[Any], str] | None = getattr(self, "_source_session_key", None)
        if callable(derive):
            source = self._chat_source(chat)
            key = derive(source)
            if getattr(source, "profile_route_rejected", False):
                return ""
            return key if key in keys else ""
        return keys[0]


def check_requirements() -> bool:
    return _truthy(get_scoped_secret("COMMAND_CENTER_ENABLED", "1"), default=True)


def validate_config(config) -> bool:
    return check_requirements()


def _env_enablement() -> dict | None:
    if not check_requirements():
        return None
    return {
        "enabled": True,
        # The owner's chat is the home channel (where scheduled jobs and notices go) unless set otherwise.
        **seed_extra_from_env((), home_env="COMMAND_CENTER_HOME_CHANNEL", home_default=identity.owner_id()),
    }


async def _standalone_send(
    pconfig,
    chat_id: str,
    message: str,
    *,
    thread_id: str | None = None,
    media_files: list[str] | None = None,
    force_document: bool = False,
) -> dict[str, Any]:
    # Hermes takes a job's MEDIA tags out of its text before delivery; the chat shows a file from that line.
    paths = [str(m[0] if isinstance(m, (list, tuple)) else m) for m in media_files or []]
    lines = [message or "", *(f"MEDIA:{p}" for p in paths if p)]
    if paths:
        from .data import remember_media_path

        for p in paths:
            remember_media_path(p)
    mid = append_outbox(chat_id or identity.owner_id(), "\n".join(line for line in lines if line), source="cron")
    # Best-effort nudge of the live bridge, on its own thread: a blocking request here would stall the event loop.
    threading.Thread(target=_notify_bridge, args=(mid,), name="chief-outbox-notify", daemon=True).start()
    return {"success": True, "message_id": mid}


def _notify_bridge(mid) -> None:
    try:
        import urllib.request

        from . import bridge_token

        token = bridge_token.get()
        port = int(os.environ.get("CHIEF_DASHBOARD_PORT") or 7790)
        if token:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/outbox/notify",
                data=json.dumps({"id": mid}).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            urllib.request.urlopen(req, timeout=2)
    except Exception:
        pass


def register_platform(ctx) -> None:
    """Register command_center as a first-class Hermes messaging platform."""
    ctx.register_platform(
        name="command_center",
        label="Command Center",
        adapter_factory=CommandCenterAdapter,
        check_fn=check_requirements,
        validate_config=validate_config,
        env_enablement_fn=_env_enablement,
        cron_deliver_env_var="COMMAND_CENTER_HOME_CHANNEL",
        standalone_sender_fn=_standalone_send,
        allowed_users_env="COMMAND_CENTER_ALLOWED_USERS",
        allow_all_env="COMMAND_CENTER_ALLOW_ALL_USERS",
        max_message_length=0,
        emoji="🖥️",
        platform_hint=(
            "You are chatting with your owner through the Chief Command Center app (desktop and phone). "
            "Use clear markdown. Prefer concise replies suitable for phone reading. "
            "If you can't make an image or search the web because no service is set up for it, tell your owner "
            "they can pick one, add its key and try it in the app under Settings → Tools. "
            "The same page switches your tools on and off and sets up the ones that need a download, such as computer "
            "use (controlling apps on this PC) and the browser. If a task needs a tool you don't have, say so and name "
            "that page; don't stand in for computer use with scripts that move the mouse or type, unless your owner "
            "asks for that. "
            "If your owner hits a problem with the app itself (a bug, an error, something that doesn't work), tell them "
            "they can send it to the app's developer from Settings → About → Report a problem."
        ),
    )
