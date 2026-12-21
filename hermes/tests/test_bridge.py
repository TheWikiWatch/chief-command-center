"""Isolated bridge contracts. No Hermes process, real credentials or external writes."""

import base64
import importlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "hermes/plugins/chief-dashboard-bridge"
package = types.ModuleType("test_bridge_plugin")
package.__path__ = [str(PLUGIN)]
sys.modules[package.__name__] = package
constants = types.ModuleType("hermes_constants")
constants.get_default_hermes_root = lambda: str(ROOT / "hermes/tests/.runtime/hermes")
constants.named_profile_is_deleted = lambda _: False
sys.modules["hermes_constants"] = constants
# No PyYAML install is needed for these boundary tests. Parsing itself is not mocked in production.
try:
    import yaml
except ImportError:
    yaml = types.ModuleType("yaml")
    yaml.load = lambda text, **kwargs: json.loads(text)
    loader = types.ModuleType("yaml.loader")
    loader.SafeLoader = object
    sys.modules["yaml"] = yaml
    sys.modules["yaml.loader"] = loader
data = importlib.import_module("test_bridge_plugin.data")
server = importlib.import_module("test_bridge_plugin.server")
routes = importlib.import_module("test_bridge_plugin.routes")
media = importlib.import_module("test_bridge_plugin.media")
vapid = importlib.import_module("test_bridge_plugin.vapid")
webpush = importlib.import_module("test_bridge_plugin.webpush")
identity = importlib.import_module("test_bridge_plugin.identity")
bridge_token = importlib.import_module("test_bridge_plugin.bridge_token")


class AttachmentNoteTests(unittest.TestCase):
    def test_hermes_image_notes_and_the_vision_hint_leave_the_bubble(self):
        stored = (
            "[The user sent an image~ Here's what I can see:\nA red square.]\n"
            "[If you need a closer look, use vision_analyze with image_url: D:\\synthetic\\cache\\inbound\\up_1_dot.png ~]\n\n"
            "stream check with a picture"
        )
        self.assertEqual(data.strip_agent_attachment_notes(stored), "stream check with a picture")
        alone = "[If you need a closer look, use vision_analyze with image_url: /tmp/x.png]\nwhat is this?"
        self.assertEqual(data.strip_agent_attachment_notes(alone), "what is this?")


class ByteRangeTests(unittest.TestCase):
    def test_ranges_including_the_suffix_form(self):
        self.assertEqual(server.byte_range("bytes=0-99", 1000), (0, 99, True))
        self.assertEqual(server.byte_range("bytes=900-", 1000), (900, 999, True))
        self.assertEqual(server.byte_range("bytes=-100", 1000), (900, 999, True))  # the last 100 bytes
        self.assertEqual(server.byte_range("bytes=-5000", 1000), (0, 999, True))
        self.assertEqual(server.byte_range("bytes=0-99999", 1000), (0, 999, True))
        self.assertEqual(server.byte_range("bytes=x-y", 1000), (0, 999, False))
        self.assertEqual(server.byte_range("", 1000), (0, 999, False))
        self.assertEqual(server.byte_range("bytes=0-10", 0), (0, 0, False))


class BridgeTokenTests(unittest.TestCase):
    """The token is read once and leaves the environment, so the agent's commands can't inherit it."""

    def tearDown(self):
        sys.modules.pop(bridge_token._HOLDER, None)
        os.environ.pop(bridge_token.ENV, None)

    def test_take_removes_it_from_the_environment(self):
        os.environ[bridge_token.ENV] = "  secret-from-desktop  "
        self.assertEqual(bridge_token.take(""), "secret-from-desktop")
        self.assertNotIn(bridge_token.ENV, os.environ)
        self.assertEqual(bridge_token.get(), "secret-from-desktop")

    def test_plugin_config_wins_and_the_environment_is_still_cleared(self):
        os.environ[bridge_token.ENV] = "from-env"
        self.assertEqual(bridge_token.take("from-config"), "from-config")
        self.assertNotIn(bridge_token.ENV, os.environ)

    def test_a_second_take_keeps_the_first_token(self):
        os.environ[bridge_token.ENV] = "first"
        bridge_token.take("")
        self.assertEqual(bridge_token.take(""), "first")

    def test_a_fresh_copy_of_the_plugin_still_finds_the_token(self):
        # Hermes can import the plugin again in the same gateway (its globals empty, the environment already
        # cleared). That copy must still get the token, or it skips registering the Command Center platform and
        # every dashboard message is refused as "Unauthorized user".
        import importlib.util

        os.environ[bridge_token.ENV] = "from-desktop"
        bridge_token.take("")
        spec = importlib.util.spec_from_file_location("fresh_bridge_token", Path(bridge_token.__file__))
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        self.assertNotIn(bridge_token.ENV, os.environ)
        self.assertEqual(fresh.take(""), "from-desktop")
        self.assertEqual(fresh.get(), "from-desktop")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.home = Path(self.temp.name).resolve()
        assert self.home.is_relative_to(scratch.resolve())
        self.addCleanup(self.temp.cleanup)
        self.patch_home = patch.object(data, "chief_home", return_value=self.home)
        self.patch_home.start()
        self.addCleanup(self.patch_home.stop)
        data._recent_media_paths.clear()

    def database(self):
        conn = sqlite3.connect(self.home / "state.db")
        self.addCleanup(conn.close)
        conn.executescript("""
            CREATE TABLE sessions (id TEXT, session_key TEXT, last_activity_at INTEGER, source TEXT);
            INSERT INTO sessions VALUES ('s', 'session', 1, 'discord');
            CREATE TABLE messages (id INTEGER PRIMARY KEY, role TEXT, content TEXT, timestamp TEXT,
                                   tool_calls TEXT, session_id TEXT, active INTEGER);
        """)
        return conn

    def test_filtered_rows_advance_cursor_without_losing_reply(self):
        with self.database() as conn:
            conn.execute("INSERT INTO messages VALUES (1, 'user', 'go', '', NULL, 's', 1)")
            conn.executemany("INSERT INTO messages VALUES (?, 'tool', '', '', NULL, 's', 1)", [(i,) for i in range(2, 722)])
            conn.execute("INSERT INTO messages VALUES (722, 'assistant', 'later reply', '', NULL, 's', 1)")
        first = data.transcript("session", after_id=1)
        self.assertEqual(first["messages"], [])
        self.assertEqual(first["lastId"], 721)
        second = data.transcript("session", after_id=first["lastId"])
        self.assertEqual([m["id"] for m in second["messages"]], [722])

    def test_scheduled_messages_copied_into_the_chat_stay_out_of_it(self):
        # The morning brief is mirrored into the session (attach_to_session) so Chief knows its questions;
        # the chat shows it once, as a notice, never as the owner's own message.
        with self.database() as conn:
            conn.executemany(
                "INSERT INTO messages VALUES (?, ?, ?, '1', NULL, 's', 1)",
                [
                    (1, "user", "hello"),
                    (2, "user", "[Cron delivery: Second Brain: morning brief]\n# Morning brief\n1. Pick a date?"),
                    (3, "user", "1. Friday"),
                    (4, "assistant", "Filed: Friday."),
                ],
            )
        page = data.transcript("session", after_id=1)
        self.assertEqual([m["id"] for m in page["messages"]], [3, 4])
        self.assertEqual(page["lastId"], 4)

    def test_compaction_copies_are_marked_as_replays(self):
        # Rows 2-4 are the originals. Compaction archives them and re-inserts the tail as 6-8, stamped
        # at the marker's time (assistant) or their old time (user). 9 is a genuinely new reply.
        db = self.database()
        with db as conn:
            conn.executemany(
                "INSERT INTO messages VALUES (?, ?, ?, ?, NULL, 's', 0)",
                [
                    (2, "user", "status?", "100.0"),
                    (3, "assistant", "all green", "101.0"),
                    (4, "assistant", "next up", "102.0"),
                ],
            )
            conn.executemany(
                "INSERT INTO messages VALUES (?, ?, ?, ?, NULL, 's', 1)",
                [
                    (5, "user", "[CONTEXT COMPACTION] summary", "500.0"),
                    (6, "user", "status?", "100.0"),
                    (7, "assistant", "all green", "500.0"),
                    (8, "assistant", "next up", "500.0"),
                    (9, "assistant", "fresh reply", "503.5"),
                ],
            )
        page = data.transcript("session", after_id=4)
        self.assertEqual([(m["id"], bool(m.get("replay"))) for m in page["messages"]], [(5, False), (6, True), (7, True), (8, True), (9, False)])
        # A reader that joins after the compaction pages past the block and sees nothing flagged.
        self.assertEqual([m.get("replay") for m in data.transcript("session", after_id=8)["messages"]], [None])
        # Right after a compaction, before any new row, the whole tail is still a replay.
        with db as conn:
            conn.execute("DELETE FROM messages WHERE id = 9")
        self.assertTrue(all(m.get("replay") for m in data.transcript("session", after_id=5)["messages"]))

    def test_visible_limit_does_not_skip_next_page(self):
        with self.database() as conn:
            conn.executemany("INSERT INTO messages VALUES (?, 'assistant', 'reply', '', NULL, 's', 1)", [(i,) for i in range(1, 252)])
        first = data.transcript("session", after_id=1)
        second = data.transcript("session", after_id=first["lastId"])
        self.assertEqual(len(first["messages"]), 120)
        self.assertEqual(second["messages"][0]["id"], 122)

    def test_token_is_denied_under_root_and_when_remembered(self):
        token = self.home / ".token"
        token.write_text("synthetic-not-a-credential", encoding="utf-8")
        image = self.home / "picture.png"
        image.write_bytes(b"synthetic")
        with patch.object(data, "_allow_roots", return_value=[self.home]):
            self.assertIsNone(data.file_is_allowed(str(token)))
            data.remember_media_path(str(token))
            self.assertIsNone(data.file_is_allowed(str(token)))
            self.assertEqual(data.file_is_allowed(str(image))[1], "image/png")

    def test_sqlite_files_and_streams_are_never_served(self):
        for name in ("state.db", "state.db-wal", "state.db-shm", "kanban.db", "cache.sqlite3"):
            (self.home / name).write_bytes(b"synthetic")
        image = self.home / "picture.png"
        image.write_bytes(b"synthetic")
        with patch.object(data, "_allow_roots", return_value=[self.home]):
            for name in ("state.db", "state.db-wal", "state.db-shm", "kanban.db", "cache.sqlite3"):
                data.remember_media_path(str(self.home / name))
                self.assertIsNone(data.file_is_allowed(str(self.home / name)), name)
            self.assertIsNone(data.file_is_allowed(str(image) + ":hidden"))
            self.assertIsNone(data.file_is_allowed(str(image) + "::$DATA"))
            self.assertIsNotNone(data.file_is_allowed(str(image)))

    def test_network_paths_are_never_touched(self):
        # Resolving one would connect to that host with the owner's credentials: refused before any file call.
        paths = (
            "\\\\203.0.113.9\\share\\x.png",
            "//203.0.113.9/share/x.png",
            "\\/203.0.113.9/share/x.png",
            "\\\\?\\UNC\\h\\s\\x.png",
            "\\??\\UNC\\h\\s\\x.png",
        )
        with (
            patch.object(data.Path, "resolve", side_effect=AssertionError("resolved")),
            patch.object(data.Path, "is_file", side_effect=AssertionError("tested")),
        ):
            for raw in paths:
                with self.subTest(raw=raw):
                    data.remember_media_path(raw)
                    self.assertIsNone(data.file_is_allowed(raw))
        self.assertNotIn(paths[0], data._recent_media_paths)

    def test_hermes_logs_sessions_and_config_are_never_served(self):
        root = self.home / "hermes-root"
        for rel in (
            "logs/gateway.log",
            "sessions/sessions.json",
            "memories/MEMORY.md",
            "profiles/chief/config.yaml",
            "profiles/chief/logs/agent.png",
            "image_cache/shot.png",
        ):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(b"synthetic")
        with patch.object(data, "install_root", return_value=root), patch.object(data, "_allow_roots", return_value=[root]):
            for rel in ("logs/gateway.log", "sessions/sessions.json", "memories/MEMORY.md", "profiles/chief/config.yaml", "profiles/chief/logs/agent.png"):
                data.remember_media_path(str(root / rel))
                self.assertIsNone(data.file_is_allowed(str(root / rel)), rel)
            self.assertEqual(data.file_is_allowed(str(root / "image_cache/shot.png"))[1], "image/png")

    def test_only_media_paths_are_remembered_and_the_memory_is_bounded(self):
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "notes.ini").write_text("synthetic", encoding="utf-8")
        (outside / "chart.png").write_bytes(b"synthetic")
        with patch.object(data, "_allow_roots", return_value=[]):
            data.remember_media_path(str(outside / "notes.ini"))
            self.assertIsNone(data.file_is_allowed(str(outside / "notes.ini")))
            data.remember_media_path(str(outside / "chart.png"))
            self.assertIsNotNone(data.file_is_allowed(str(outside / "chart.png")))
        for i in range(data._RECENT_MEDIA_MAX + 50):
            data.remember_media_path(f"D:/synthetic/{i}.png")
        self.assertLessEqual(len(data._recent_media_paths), data._RECENT_MEDIA_MAX)

    def test_profile_names_cannot_leave_the_profiles_folder(self):
        for name in ("..", "../..", "chief/../..", "Chief", "a" * 70, ""):
            self.assertEqual(data.profile_peek(name), {"ok": False, "error": "That bot isn't on the team any more."}, name)
            self.assertIsNone(data.avatar_bytes(name), name)

    def handler(self, bridge, path, body: bytes, length=None):
        handler_class = server._make_handler(bridge)
        h = object.__new__(handler_class)
        h.path = path
        h.command = "POST"
        h.headers = {"Content-Length": str(len(body) if length is None else length), "Authorization": "Bearer test"}
        h.client_address = ("127.0.0.1", 1)
        h.rfile = types.SimpleNamespace(read=lambda n: body[:n])
        out = {}
        h._reject = lambda code, msg: out.update(code=code, error=msg)
        h._json = lambda payload, code=200: out.update(code=code, payload=payload)
        return h, out

    def test_cut_off_body_is_reported_not_treated_as_empty(self):
        bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
        sent = []
        bridge.send = lambda *a: sent.append(a) or {"ok": True}
        for body in (b'{"text": "hi", "attachments": [{"data_url": "data:', b"[1, 2]"):
            h, out = self.handler(bridge, "/send", body)
            h.do_POST()
            self.assertEqual(out["code"], 400)
        h, out = self.handler(bridge, "/send", b"{}", length=-1)
        h.do_POST()
        self.assertEqual(out["code"], 400)
        self.assertEqual(sent, [])
        h, out = self.handler(bridge, "/send", b'{"text": "hi"}')
        h.do_POST()
        self.assertEqual(out["payload"], {"ok": True})

    def test_token_in_query_string_is_not_accepted(self):
        bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
        h, _ = self.handler(bridge, "/health?token=test", b"")
        h.headers = {}
        self.assertFalse(h._authorized())
        h.headers = {"Authorization": "Bearer test"}
        self.assertTrue(h._authorized())
        # A header carries Latin-1: a token outside ASCII is refused, not a crash.
        h.headers = {"Authorization": "Bearer tést"}
        self.assertFalse(h._authorized())

    def test_text_that_looks_like_json_is_what_was_typed(self):
        for typed in ('{"name": "x"}', '{"url": "https://example.com/a.png"}', "[1, 2]"):
            with self.subTest(typed=typed):
                self.assertEqual(data.parse_message_content(typed), (typed, []))
        # Hermes's own structured content is still read as parts.
        self.assertEqual(data.parse_message_content('[{"type": "text", "text": "hello"}]')[0], "hello")

    def test_failed_send_leaves_no_uploads_behind(self):
        image = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
        inbound = self.home / "cache" / "inbound"
        with patch.dict(os.environ, {"COMMAND_CENTER_ENABLED": "1"}):
            bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
            bridge._started -= 600  # past start-up: no waiting for an adapter that isn't coming
            with patch.object(data, "resolve_session_key", return_value={"sessionKey": "agent:main:command_center:dm:owner", "platform": "command_center"}):
                detached = bridge.send("look", [{"name": "a.png", "mime": "image/png", "data_url": image}])
                self.assertFalse(detached["ok"])
                self.assertFalse(inbound.exists() and any(inbound.iterdir()))

                class Refuses:
                    def queue_user_text(self, *_):
                        return False

                bridge.command_center_adapter = Refuses()
                with patch.object(server, "_live_command_center_adapter", return_value=None):
                    refused = bridge.send("look", [{"name": "a.png", "mime": "image/png", "data_url": image}])
        self.assertFalse(refused["ok"])
        self.assertEqual(list(inbound.iterdir()), [])

    def test_retry_with_same_send_id_reaches_chief_once(self):
        queued = []

        class Adapter:
            def __init__(self):
                self.accept = False

            def queue_user_text(self, text, media=None, message_type="text"):
                queued.append(text)
                return self.accept

        adapter = Adapter()
        with patch.dict(os.environ, {"COMMAND_CENTER_ENABLED": "1"}):
            bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
            bridge.command_center_adapter = adapter
            bind = {"sessionKey": "agent:main:command_center:dm:owner", "platform": "command_center"}
            with patch.object(data, "resolve_session_key", return_value=bind), patch.object(server, "_live_command_center_adapter", return_value=None):
                self.assertFalse(bridge.send("hi", [], "id-1")["ok"])  # refused: the id stays reusable
                adapter.accept = True
                self.assertTrue(bridge.send("hi", [], "id-1")["ok"])
                again = bridge.send("hi", [], "id-1")
                self.assertTrue(again["ok"])
                self.assertTrue(again.get("duplicate"))
                self.assertTrue(bridge.send("hi", [], "id-2")["ok"])
                self.assertTrue(bridge.send("hi", [])["ok"])
        self.assertEqual(len(queued), 4)

    def test_a_send_that_fails_after_its_id_was_claimed_is_released_not_dropped(self):
        # A full disk while saving a photo used to keep the id: the dashboard's retry then came back "duplicate".
        queued = []

        class Adapter:
            def queue_user_text(self, text, media=None, message_type="text"):
                queued.append(text)
                return True

        image = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
        with patch.dict(os.environ, {"COMMAND_CENTER_ENABLED": "1"}):
            bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
            bridge.command_center_adapter = Adapter()
            bind = {"sessionKey": "agent:main:command_center:dm:owner", "platform": "command_center"}
            with patch.object(data, "resolve_session_key", return_value=bind), patch.object(server, "_live_command_center_adapter", return_value=None):
                with (
                    patch.object(data, "compose_user_turn", side_effect=OSError(28, "No space left on device", "D:\\synthetic\\x.png")),
                    self.assertLogs("chief-dashboard-bridge", level="WARNING"),
                ):
                    failed = bridge.send("look", [{"name": "a.png", "mime": "image/png", "data_url": image}], "id-9")
                self.assertEqual(failed, {"ok": False, "error": "Couldn't send that. Try again."})  # no path, no errno text
                self.assertEqual(list((self.home / "cache" / "inbound").iterdir()), [])
                again = bridge.send("look", [{"name": "a.png", "mime": "image/png", "data_url": image}], "id-9")
        self.assertTrue(again["ok"])
        self.assertNotIn("duplicate", again)
        self.assertEqual(len(queued), 1)

    def test_uploads_are_all_or_nothing(self):
        image = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
        items = [{"name": f"{n}.png", "mime": "image/png", "data_url": image} for n in ("one", "two", "three")]
        inbound = self.home / "cache" / "inbound"
        real = Path.write_bytes
        writes = []

        def fill_up(path, payload):
            writes.append(path)
            if len(writes) == 3:
                raise OSError(28, "No space left on device")
            return real(path, payload)

        with patch.object(Path, "write_bytes", fill_up), self.assertRaises(data.UploadError) as caught:
            data.stage_uploads(items)
        self.assertEqual(str(caught.exception), "Couldn't save three.png on this PC. Check there's free space, then try again.")
        self.assertEqual(list(inbound.iterdir()), [], "the two already saved are removed")
        self.assertEqual(data._recent_media_paths, {})
        bad = [*items[:2], {"name": "x.png", "data_url": "not a data url"}]
        with self.assertRaises(data.UploadError):
            data.stage_uploads(bad)
        self.assertEqual(list(inbound.iterdir()), [])

    def test_a_fresh_start_waits_for_the_confirmation_only_when_hermes_asks_for_one(self):
        queued, asked = [], []

        class Adapter:
            _active_sessions: dict = {}

            def queue_user_text(self, text, media=None, message_type="text"):
                queued.append(text)
                return True

        slash = types.ModuleType("tools.slash_confirm")
        slash.get_pending = lambda key: asked.append(key) or {"command": "/new"}
        tools = types.ModuleType("tools")
        tools.slash_confirm = slash
        bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
        bridge.command_center_adapter = Adapter()
        bind = {"sessionKey": "agent:main:command_center:dm:owner", "platform": "command_center"}
        with (
            patch.dict(sys.modules, {"tools": tools, "tools.slash_confirm": slash}),
            patch.object(data, "resolve_session_key", return_value=bind),
            patch.object(server, "_live_command_center_adapter", return_value=None),
        ):
            (self.home / "config.yaml").write_text(json.dumps({"approvals": {"destructive_slash_confirm": False}}), encoding="utf-8")
            data.forget_yaml(self.home / "config.yaml")
            started = time.monotonic()
            self.assertTrue(bridge.fresh_start()["ok"])
            self.assertLess(time.monotonic() - started, 1.0)
            self.assertEqual((queued, asked), (["/new"], []))  # Hermes runs it at once: nothing to answer
            (self.home / "config.yaml").write_text(json.dumps({"model": {}}), encoding="utf-8")
            data.forget_yaml(self.home / "config.yaml")
            self.assertTrue(bridge.fresh_start()["ok"])
        self.assertEqual(queued, ["/new", "/new", "/approve"])  # on when unset, as Hermes reads it

    def test_only_the_message_hermes_would_take_back_is_taken_back(self):
        queued, last = [], [7]

        class Adapter:
            _active_sessions: dict = {}

            def queue_user_text(self, text, media=None, message_type="text"):
                queued.append(text)
                last[0] = 3  # Hermes runs it: the message before it is now the last one
                return True

        bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
        bridge.command_center_adapter = Adapter()
        bind = {"sessionKey": "agent:main:command_center:dm:owner", "platform": "command_center"}
        (self.home / "config.yaml").write_text(json.dumps({"approvals": {"destructive_slash_confirm": False}}), encoding="utf-8")
        data.forget_yaml(self.home / "config.yaml")
        with (
            patch.object(data, "resolve_session_key", return_value=bind),
            patch.object(server, "_live_command_center_adapter", return_value=None),
            patch.object(data, "last_owner_turn", side_effect=lambda sk: last[0]),
        ):
            for stale in (0, 5, 8):
                self.assertEqual(bridge.take_back(stale)["code"], "gone")
            with patch.object(bridge, "generating", return_value=True):
                self.assertEqual(bridge.take_back(7)["code"], "busy")
            self.assertEqual(queued, [])
            self.assertTrue(bridge.take_back(7)["ok"])
        self.assertEqual(queued, ["/undo"])
        self.assertTrue(server.chat_state.busy_line('↩️ Undid 1 turn(s) (2 message(s)).\nBacked up to: "x"'))

    def test_a_reason_goes_with_a_denial_only_once_hermes_accepts_who_is_answering(self):
        lock = threading.RLock()
        entry = types.SimpleNamespace(data={}, card_deny_only=False, reason=None, result=None)
        allowed, seen = [False], []

        def card(session_key, choice, request_id, *, actor_id=None, extra=None):
            seen.append((choice, actor_id, entry.reason))
            if not allowed[0]:
                return 0
            entry.result = choice
            return 1

        api = types.SimpleNamespace(
            _lock=lock,
            _entry_for_request=lambda sk, rid: entry if (sk, rid) == ("owner", "r1") else None,
            get_pending_gateway_approval=lambda sk: {"request_id": "r1", "command": "Example"},
            resolve_gateway_approval_card=card,
        )
        adapter = types.SimpleNamespace(config=types.SimpleNamespace(extra={}))
        with patch.object(data, "_approval_api", return_value=api):
            refused = data.resolve_approval("owner", "r1", "deny", actor="me", adapter=adapter, reason="use the other folder")
            self.assertFalse(refused["ok"])
            self.assertIsNone(entry.reason, "a refused answer leaves the request as it was")
            allowed[0] = True
            told = data.resolve_approval("owner", "r1", "deny", actor="me", adapter=adapter, reason="  use the\nother folder ")
            self.assertEqual((told["ok"], told["reasonSent"], entry.reason), (True, True, "use the other folder"))
            entry.result, entry.reason = None, None
            data.resolve_approval("owner", "r1", "once", actor="me", adapter=adapter, reason="never with a yes")
            self.assertIsNone(entry.reason)
        self.assertEqual([s[:2] for s in seen], [("deny", "me"), ("deny", "me"), ("once", "me")])

    def test_load_earlier_is_offered_only_when_there_is_something_earlier(self):
        with self.database() as conn:
            conn.execute("INSERT INTO messages VALUES (1, 'session_meta', '{}', '1.0', NULL, 's', 1)")
            conn.execute("INSERT INTO messages VALUES (2, 'user', 'hello', '2.0', NULL, 's', 1)")
            conn.execute("INSERT INTO messages VALUES (3, 'assistant', 'hi', '3.0', NULL, 's', 0)")
            conn.execute("INSERT INTO messages VALUES (4, 'user', 'again', '4.0', NULL, 's', 1)")
        self.assertFalse(data.has_rows_before("session", 2))
        self.assertTrue(data.has_rows_before("session", 4))  # an archived row counts: Load earlier reads those
        self.assertFalse(data.has_rows_before("", 4))
        self.assertFalse(data.has_rows_before("session", 0))

    def test_only_the_bridges_own_refusals_reach_the_owner_as_written(self):
        boom = RuntimeError("Cannot run: job 'x' is completed. Use 'hermes cron resume x' in E:\\private-folder")
        with self.assertLogs("chief-dashboard-bridge", level="WARNING") as logs:
            self.assertEqual(server._guarded(lambda: (_ for _ in ()).throw(boom)), {"ok": False, "error": "That didn't work. Try again."})
        self.assertIn("RuntimeError", logs.output[0])
        self.assertNotIn("private-folder", logs.output[0])
        refused = server.threads.ThreadError("That thread is archived.")
        self.assertEqual(server._guarded(lambda: (_ for _ in ()).throw(refused)), {"ok": False, "error": "That thread is archived."})
        missing = server.hermes_api.HermesMissing("tools.approval.x")
        self.assertIn("can't do that from the app", server._guarded(lambda: (_ for _ in ()).throw(missing))["error"])

    def test_an_oversized_send_says_so_in_words(self):
        bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
        h, out = self.handler(bridge, "/send", b"{}", length=81 * 1024 * 1024)
        h.do_POST()
        self.assertEqual((out["code"], out["error"]), (413, "That's too big to send. Send fewer or smaller files."))

    def test_media_tag_only_takes_real_paths(self):
        # Prose that mentions MEDIA: stays text; it used to become a fake file chip.
        text, atts = data._extract_media_from_text("The MEDIA: tag lists files (preview, auth). It powers the thumbnails.md")
        self.assertEqual(atts, [])
        self.assertIn("MEDIA: tag lists files", text)
        # Real paths still become attachments, including paths with spaces and several tags.
        text, atts = data._extract_media_from_text("Here you go\nMEDIA:C:\\Users\\me\\My Pictures\\a b.png MEDIA:E:/clips/x.mp4")
        self.assertEqual([a["name"] for a in atts], ["a b.png", "x.mp4"])
        self.assertEqual(text, "Here you go")
        # A path followed by more words on the same line keeps the words as text.
        text, atts = data._extract_media_from_text("MEDIA:C:\\out\\report.pdf is ready for review")
        self.assertEqual([a["name"] for a in atts], ["report.pdf"])
        self.assertEqual(text, "is ready for review")
        text, atts = data._extract_media_from_text("MEDIA:https://example.com/p.png")
        self.assertEqual([a["kind"] for a in atts], ["image"])

    def test_platform_fallback_and_attachment(self):
        env = {"COMMAND_CENTER_ENABLED": "1"}
        discord_keys = ["agent:main:discord:group:1546:owner"]
        with (
            patch.object(data, "_allowed_user_id", return_value="owner"),
            patch.object(data, "_session_keys_from_db", return_value=discord_keys),
            patch.dict(os.environ, env),
        ):
            bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
            bound = bridge.binding()
            self.assertEqual(bound["platform"], "command_center")
            self.assertNotIn("discord", bound["sessionKey"])
            bridge.command_center_adapter = object()
            self.assertEqual(bridge.binding()["platform"], "command_center")
            pending = data.resolve_session_key("agent:main:command_center:dm:owner")
            self.assertEqual(pending["kind"], "command_center-pending")
            self.assertEqual(pending["sessionKey"], "agent:main:command_center:dm:owner")
            self.assertFalse(pending["bound"])

    def test_discord_fallback_only_when_command_center_disabled(self):
        with (
            patch.object(data, "_allowed_user_id", return_value="owner"),
            patch.object(data, "_session_keys_from_db", return_value=["agent:main:discord:dm:owner"]),
            patch.dict(os.environ, {"COMMAND_CENTER_ENABLED": "0"}),
        ):
            bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
            self.assertEqual(bridge.binding()["platform"], "discord")

    def test_uploads_are_staged_inlined_and_handed_to_chief(self):
        note = b"hello from the file"
        payload = "data:text/plain;base64," + base64.b64encode(note).decode("ascii")
        image = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
        staged = data.stage_uploads(
            [
                {"name": "notes.txt", "mime": "text/plain", "data_url": payload},
                {"name": "shot.png", "mime": "image/png", "data_url": image},
            ]
        )
        self.assertEqual(staged[0]["inline"], "hello from the file")
        self.assertFalse(staged[1]["inline"])
        self.assertTrue(Path(staged[0]["path"]).is_file())
        composed = data.compose_user_turn("look", staged)
        self.assertIn("MEDIA:", composed["text"])
        self.assertIn("[Content of notes.txt]:", composed["text"])
        self.assertEqual(composed["message_type"], "document")
        self.assertTrue(composed["media"][0]["inlined"])
        visible, attachments = data.parse_message_content(
            "[The user sent a document: 'notes.txt'. It is saved at: " + staged[0]["path"] + "]\n\n" + composed["text"]
        )
        visible = data.strip_agent_attachment_notes(visible)
        self.assertEqual(visible, "look")
        self.assertEqual(len(attachments), 2)
        seen = {}

        class Adapter:
            def queue_user_text(self, text, media=None, message_type="text"):
                seen["text"] = text
                seen["media"] = media
                seen["message_type"] = message_type
                return True

        with patch.dict(os.environ, {"COMMAND_CENTER_ENABLED": "1"}):
            bridge = server.BridgeServer(
                token="test",
                port=0,
                session_key_override="agent:main:command_center:dm:owner",
                inject=lambda *_: False,
            )
            bridge.command_center_adapter = Adapter()
            with patch.object(
                data, "resolve_session_key", return_value={"sessionKey": "agent:main:command_center:dm:owner", "platform": "command_center", "kind": "dm"}
            ):
                result = bridge.send(
                    "look",
                    [
                        {"name": "notes.txt", "mime": "text/plain", "data_url": payload},
                        {"name": "shot.png", "mime": "image/png", "data_url": image},
                    ],
                )
        self.assertTrue(result["ok"])
        self.assertEqual(seen["message_type"], "document")
        self.assertEqual(len(seen["media"]), 2)
        self.assertIn("look", seen["text"])

    def test_send_does_not_inject_into_discord_when_command_center_enabled(self):
        injected = []
        with patch.dict(os.environ, {"COMMAND_CENTER_ENABLED": "1"}):
            bridge = server.BridgeServer(
                token="test",
                port=0,
                session_key_override="agent:main:discord:group:1546:owner",
                inject=lambda text, sk: injected.append((text, sk)) or True,
            )
            bridge._started -= 600  # long past start-up: a missing adapter is a fault, reported at once
            started = time.monotonic()
            result = bridge.send("hello")
        self.assertFalse(result["ok"])
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(injected, [])
        self.assertIn("not attached", result["error"].lower())

    def test_a_send_right_after_start_waits_for_the_adapter(self):
        received = []

        class Adapter:
            def queue_user_text(self, text, media=None, message_type="text"):
                received.append(text)
                return True

        with patch.dict(os.environ, {"COMMAND_CENTER_ENABLED": "1"}):
            bridge = server.BridgeServer(token="test", port=0, session_key_override="agent:main:command_center:dm:owner", inject=lambda text, sk: False)
            threading.Timer(0.6, lambda: setattr(bridge, "command_center_adapter", Adapter())).start()
            result = bridge.send("hello")
        self.assertTrue(result["ok"], result)
        self.assertEqual(received, ["hello"])

    def test_a_slow_start_still_gets_the_message(self):
        # The 0.1.36 release's smoke test: the adapter attached 17 s after the bridge, past the old fixed 15 s wait.
        with patch.dict(os.environ, {"COMMAND_CENTER_ENABLED": "1"}):
            bridge = server.BridgeServer(token="test", port=0, session_key_override="agent:main:command_center:dm:owner", inject=lambda text, sk: False)
        clock = [bridge._started + 2.0]  # sent 2 s after the bridge started

        def sleep(seconds):
            clock[0] += seconds
            if clock[0] - bridge._started >= 17.0:
                bridge.command_center_adapter = object()

        with patch.object(server.time, "monotonic", lambda: clock[0]), patch.object(server.time, "sleep", side_effect=sleep):
            adapter = bridge._attached_adapter()
        self.assertIsNotNone(adapter)
        self.assertGreaterEqual(clock[0] - bridge._started, 17.0)  # waited past the old fixed 15 s

    def test_a_send_the_chief_cant_take_yet_is_retried_by_the_dashboard(self):
        with patch.dict(os.environ, {"COMMAND_CENTER_ENABLED": "1"}):
            bridge = server.BridgeServer(token="test", port=0, session_key_override="agent:main:command_center:dm:owner", inject=lambda text, sk: False)
            bridge._started -= 600
            result = bridge.send("hello")
        self.assertFalse(result["ok"])
        self.assertTrue(result["retry"])
        route = routes.find(routes.build(bridge), "POST", "/send")
        req = routes.Request(handler=None, path="/send", qs={}, body={"text": "hello"})
        answer = route.run(req)
        self.assertEqual(answer[1], 503)  # the dashboard's outbox queues a 503 and sends it on its own

    def test_native_approval_waits_for_the_matching_rendered_card(self):
        current = {"request_id": "r1", "command": "Example", "allow_session": True}
        entry = types.SimpleNamespace(data=current, card_deny_only=True)
        api = types.SimpleNamespace(
            _lock=threading.RLock(),
            _gateway_queues={"owner": [entry]},
            get_pending_gateway_approval=lambda sk: dict(current),
            restrict_gateway_approval_card_to_deny=lambda *a: self.fail("Changed native policy"),
        )
        with patch.object(data, "_approval_api", return_value=api):

            def options():
                card = data.pending_approval("owner")
                return tuple(card[k] for k in ("allowOnce", "allowSession", "allowPermanent"))

            self.assertEqual(options(), (False, False, False))
            self.assertFalse(data.resolve_approval("owner", "r1", "once")["ok"])
            self.assertTrue(entry.card_deny_only)
            entry.card_deny_only = False
            self.assertEqual(options(), (True, True, True))
            self.assertFalse(data.pending_approval("different")["allowOnce"])
            entry.card_deny_only = 0
            self.assertEqual(options(), (False, False, False))
            entry.card_deny_only = False
            current["card_deny_only"] = True
            self.assertEqual(options(), (False, False, False))
            current.pop("card_deny_only")
            entry.data = dict(current, request_id="r2")
            self.assertEqual(options(), (False, False, False))
            entry.data = dict(current, command="Different")
            self.assertEqual(options(), (False, False, False))
            api._gateway_queues.clear()
            self.assertEqual(options(), (False, False, False))
            del api._lock
            self.assertEqual(options(), (False, False, False))

    def test_native_approval_keeps_legacy_rules_and_no_implicit_widening(self):
        item = {"request_id": "r", "command": "Example", "allow_session": False}
        api = types.SimpleNamespace(get_pending_gateway_approval=lambda sk: dict(item))
        with patch.object(data, "_approval_api", return_value=api):
            self.assertTrue(data.pending_approval("owner")["allowOnce"])
            self.assertFalse(data.pending_approval("owner")["allowSession"])
            api.list_gateway_approval_authority = lambda sk: []
            self.assertFalse(data.pending_approval("owner")["allowOnce"])
            item["card_deny_only"] = False
            self.assertTrue(data.pending_approval("owner")["allowOnce"])
            item["deny_only"] = True
            self.assertFalse(data.pending_approval("owner")["allowOnce"])

    def test_approval_requires_specific_request(self):
        self.assertFalse(data.resolve_approval("session", "", "always")["ok"])

    def test_mail_preview_cannot_authorize_other_actions(self):
        current = {"request_id": "mail", "command": "<terminal> (plugin approval rule)", "description": "Preview… (42 more characters)"}
        api = types.SimpleNamespace(get_pending_gateway_approval=lambda sk: current)
        with patch.object(data, "_approval_api", return_value=api):
            for kind in ("mail-send", "mail-other:opaque", "file-share", "calendar-invite"):
                current["pattern_key"] = f"plugin_rule:chief:{kind}"
                card = data.pending_approval("session")
                self.assertTrue(card["allowOnce"])
                self.assertFalse(card["allowSession"] or card["allowPermanent"])
                for choice in ("session", "always"):
                    self.assertFalse(data.resolve_approval("session", "mail", choice)["ok"])

    def test_events_reaches_sse_not_avatar_handler(self):
        bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
        handler_class = server._make_handler(bridge)
        handler = object.__new__(handler_class)
        handler.path = "/events"
        handler._authorized = lambda: True
        called = []
        handler._sse = lambda: called.append("sse")
        handler.do_GET()
        self.assertEqual(called, ["sse"])

    def test_blank_query_values_reach_the_long_poll(self):
        # "clarify=" / "draft=" mean "I track this and have none"; a dropped blank would read as "not tracked".
        bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
        seen: list[dict] = []
        bridge.live_transcript = lambda after, **kw: seen.append({"after": after, **kw}) or {"ok": True}
        handler_class = server._make_handler(bridge)
        handler = object.__new__(handler_class)
        handler.path = "/transcript?after=0&wait=25&gen=1&approval=&clarify=&notice=&bg=&draft="
        handler._authorized = lambda: True
        handler._json = lambda payload, code=200: None
        handler.do_GET()
        self.assertEqual(seen[0]["after"], 0)
        self.assertEqual((seen[0]["clarify"], seen[0]["notice"], seen[0]["background"], seen[0]["draft"]), ("", "", "", ""))
        self.assertEqual(seen[0]["wait"], 25)
        handler.path = "/transcript?after=5"
        handler.do_GET()
        self.assertEqual((seen[1]["after"], seen[1]["clarify"], seen[1]["draft"]), (5, None, None))

    def test_yaml_cache_returns_independent_values(self):
        fixture = self.home / "config.yaml"
        fixture.write_text('{"model": {"name": "test"}}', encoding="utf-8")
        first = data.load_yaml(fixture)
        first["model"]["name"] = "changed"
        self.assertEqual(data.load_yaml(fixture)["model"]["name"], "test")


class MediaHelperTests(unittest.TestCase):
    def test_cache_key_changes_with_file(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            f = Path(tmp) / "a.mp4"
            f.write_bytes(b"123")
            k1 = media._key(f)
            f.write_bytes(b"1234")
            self.assertNotEqual(k1, media._key(f))

    def test_preview_skips_small_and_huge(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            f = Path(tmp) / "small.mp4"
            f.write_bytes(b"x" * 10)
            self.assertEqual(media.preview_for(f), f)
            with patch.object(media, "PREVIEW_MIN_BYTES", 1), patch.object(media, "PREVIEW_MAX_BYTES", 5):
                self.assertEqual(media.preview_for(f), f)
            with patch.object(media, "PREVIEW_MIN_BYTES", 1000):
                self.assertEqual(media.preview_for(f), f)

    def test_thumb_generation_with_ffmpeg(self):
        import shutil

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not on PATH")
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            src = Path(tmp) / "sample.mp4"
            gen = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=10", str(src)],
                capture_output=True,
                text=True,
            )
            if gen.returncode != 0 or not src.is_file():
                self.skipTest("cannot synthesize sample video")
            with patch.object(media, "_cache_root", return_value=Path(tmp) / "cache"):
                out = media.thumb_for(src)
            self.assertIsNotNone(out)
            self.assertTrue(out.is_file() and out.stat().st_size > 0)


push = importlib.import_module("test_bridge_plugin.push")


class FakeWebPushError(Exception):
    def __init__(self, status):
        super().__init__(f"push service said {status}")
        self.response = types.SimpleNamespace(status_code=status)


class PushTests(unittest.TestCase):
    """Phone alerts: keys and subscriptions (vapid.py), encryption and signing (webpush.py), sending (push.py)."""

    def setUp(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        patcher = patch.object(data, "chief_home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization

        def device(endpoint):
            key = ec.generate_private_key(ec.SECP256R1())
            public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
            auth = os.urandom(16)
            return key, auth, {"endpoint": endpoint, "keys": {"p256dh": webpush.b64url_encode(public), "auth": webpush.b64url_encode(auth)}}

        vapid.public_key()  # a device subscribes only after fetching the key, which creates the pair
        self.devices = [device("https://fcm.googleapis.com/fcm/send/a"), device("https://updates.push.services.mozilla.com/wpush/v2/b")]
        for _key, _auth, sub in self.devices:
            vapid.upsert_subscription(sub)
        self.posts = []
        test = self

        class Session:
            def post(self, url, data=None, headers=None, timeout=None):
                test.posts.append({"url": url, "data": data, "headers": headers, "timeout": timeout})
                status = 410 if url.endswith("/gone") else 201
                return types.SimpleNamespace(status_code=status, text="")

        self.session = Session()

    def decrypt(self, body, key, auth):
        """Receiver side of RFC 8291, to prove what the phone would read."""
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        salt, idlen = body[:16], body[20]
        sender_public = body[21 : 21 + idlen]
        ua_public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender_public))
        ikm = webpush._hkdf_expand(webpush._hkdf_extract(auth, shared), b"WebPush: info\x00" + ua_public + sender_public, 32)
        prk = webpush._hkdf_extract(salt, ikm)
        cek = webpush._hkdf_expand(prk, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = webpush._hkdf_expand(prk, b"Content-Encoding: nonce\x00", 12)
        plain = AESGCM(cek).decrypt(nonce, body[21 + idlen :], None)
        self.assertEqual(plain[-1:], b"\x02")
        return plain[:-1]

    def test_rfc8291_example(self):
        from cryptography.hazmat.primitives.asymmetric import ec

        sender = ec.derive_private_key(int.from_bytes(webpush.b64url_decode("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        body = webpush.encrypt(
            b"When I grow up, I want to be a watermelon",
            "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
            "BTBZMqHH6r4Tts7J_aSIgg",
            salt=webpush.b64url_decode("DGv6ra1nlYgDCS1FRnbzlw"),
            sender_key=sender,
        )
        self.assertEqual(
            webpush.b64url_encode(body),
            "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN",
        )

    def test_send_sets_ttl_timeout_topic_and_signs_per_push_service(self):
        with patch.dict(os.environ, {"CHIEF_PUSH_CONTACT": "mailto:owner@example.com"}):
            result = push.send("Chief", "hello", tag="approval-abc:123", ttl=900, urgency="high", session=self.session)
        self.assertEqual(result["sent"], 2)
        public = vapid.public_key()
        for post, (key, auth, sub) in zip(self.posts, self.devices):
            self.assertEqual(post["url"], sub["endpoint"])
            self.assertEqual(post["timeout"], push.SEND_TIMEOUT)
            h = post["headers"]
            self.assertEqual((h["TTL"], h["Urgency"], h["Topic"], h["Content-Encoding"]), ("900", "high", "approval-abc123", "aes128gcm"))
            token, k = h["Authorization"].removeprefix("vapid t=").split(", k=")
            self.assertEqual(k, public)
            claims = json.loads(webpush.b64url_decode(token.split(".")[1]))
            self.assertEqual(claims["aud"], "/".join(sub["endpoint"].split("/")[:3]))  # the push service's origin
            self.assertEqual(claims["sub"], "mailto:owner@example.com")
            payload = json.loads(self.decrypt(post["data"], key, auth))
            self.assertEqual((payload["title"], payload["body"], payload["tag"]), ("Chief", "hello", "approval-abc:123"))

    def test_gone_subscription_is_dropped(self):
        vapid.upsert_subscription({"endpoint": "https://fcm.googleapis.com/fcm/send/gone", "keys": self.devices[0][2]["keys"]})
        result = push.send("Chief", "x", session=self.session)
        self.assertEqual((result["sent"], result["gone"]), (2, 1))
        self.assertEqual(
            [s["endpoint"] for s in vapid.load_subs()], ["https://fcm.googleapis.com/fcm/send/a", "https://updates.push.services.mozilla.com/wpush/v2/b"]
        )

    def test_keys_are_created_once_and_existing_keys_are_kept(self):
        first = vapid.public_key()
        self.assertEqual(vapid.public_key(), first)
        record = json.loads((self.home / "command_center_vapid.json").read_text(encoding="utf-8"))
        self.assertEqual(set(record), {"publicKey", "private_pem"})
        self.assertTrue(record["private_pem"].startswith("-----BEGIN PRIVATE" + " KEY-----"))
        vapid.private_key()  # loads

    def test_no_subscriptions_sends_nothing(self):
        vapid.save_subs([])
        self.assertEqual(push.send("Chief", "x", session=self.session)["sent"], 0)
        self.assertEqual(self.posts, [])

    def test_contact_must_be_mailto_or_https(self):
        with patch.dict(os.environ, {"CHIEF_PUSH_CONTACT": "not a url"}):
            self.assertTrue(identity.push_contact().startswith("https://"))

    def test_replies_are_plain_text_and_machine_notes_stay_quiet(self):
        queued = []
        with patch.object(push, "enqueue", lambda title, body, **kw: queued.append((title, body, kw)) or True):
            self.assertFalse(push.notify_reply("[kanban] card t_1 moved to done"))
            self.assertFalse(push.notify_reply("   "))
            self.assertTrue(push.notify_reply("## Done\n**Shipped** the [fix](http://x) in `app.ts`.\nMEDIA: E:\\out\\a.png"))
        self.assertEqual(queued[0][1], "Done Shipped the fix in app.ts.")
        self.assertEqual(queued[0][2]["tag"], "chief-reply")

    def test_plain_text_cuts_at_a_word(self):
        text = push.plain_text("word " * 100, 40)
        self.assertLessEqual(len(text), 40)
        self.assertTrue(text.endswith("word…"))

    def test_a_control_the_gateway_was_too_slow_to_confirm_is_unconfirmed_not_failed(self):
        # It may still be taken: "failed" would have the owner send it twice.
        adapter = types.SimpleNamespace(_active_sessions={})
        bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
        with (
            patch.object(bridge, "thread_bind", return_value=({"sessionKey": "agent:main:command_center:dm:owner"}, "owner")),
            patch.object(bridge, "_attached_adapter", return_value=adapter),
            patch.object(server, "_queue_inbound", side_effect=TimeoutError),
        ):
            answer = bridge.control("retry")
        self.assertEqual((answer["ok"], answer.get("uncertain")), (False, True))
        self.assertIn("unconfirmed", answer["error"])

    def test_enqueue_never_blocks_the_caller(self):
        import threading

        release = threading.Event()
        started = threading.Event()

        def slow(*args, **kwargs):
            started.set()
            release.wait(5)

        with patch.object(push, "send", slow):
            self.assertTrue(push.enqueue("Chief", "one"))
            self.assertTrue(started.wait(2))
            self.assertTrue(push.enqueue("Chief", "two"))  # returns while the first send is stuck
            release.set()
            push._queue.join()


class WatchPushTests(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        patcher = patch.object(data, "chief_home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.bridge = server.BridgeServer(token="t", port=0, session_key_override="", inject=lambda *_: True)
        self.bridge.binding = lambda: {"sessionKey": "agent:main:command_center:dm:owner"}

    def test_each_approval_is_pushed_once(self):
        sent = []
        current = {"requestId": "r1", "command": "rm -rf build"}
        with patch.object(data, "pending_approval", lambda sk: current), patch.object(push, "notify_approval", sent.append):
            self.bridge._push_new_approval()
            self.bridge._push_new_approval()
            current = {"requestId": "r2", "command": "git push"}
            self.bridge._push_new_approval()
        self.assertEqual([a["requestId"] for a in sent], ["r1", "r2"])

    def test_flags_are_seeded_quietly_then_pushed_once_each(self):
        report = self.home / "report.json"
        pushed = []

        def write(flags, mtime):
            report.write_text(json.dumps({"flags": flags}), encoding="utf-8")
            os.utime(report, (mtime, mtime))

        with patch.object(server, "learning_report_path", lambda: report), patch.object(push, "notify_flags", pushed.append):
            write([{"id": "churn:a", "title": "a churns"}], 1000)
            self.bridge._push_new_flags()
            self.assertEqual(pushed, [])  # first run: already flagged, shown in Health
            write([{"id": "churn:a"}, {"id": "memory:chief", "title": "Nova's memory is full"}], 2000)
            self.bridge._push_new_flags()
            self.bridge._push_new_flags()  # unchanged report: nothing
            write([{"id": "churn:a"}, {"id": "memory:chief"}], 3000)
            self.bridge._push_new_flags()
        self.assertEqual([[f["id"] for f in batch] for batch in pushed], [["memory:chief"]])


class LivePathTests(unittest.TestCase):
    """Long-poll transcript, Load earlier and the binding cache (PLAN-2026-09-29 phase 4)."""

    def setUp(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        patcher = patch.object(data, "chief_home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)
        conn = sqlite3.connect(self.home / "state.db")
        conn.executescript("""
            CREATE TABLE sessions (id TEXT, session_key TEXT, last_activity_at INTEGER, source TEXT);
            INSERT INTO sessions VALUES ('s', 'session', 1, 'command_center');
            CREATE TABLE messages (id INTEGER PRIMARY KEY, role TEXT, content TEXT, timestamp TEXT,
                                   tool_calls TEXT, session_id TEXT, active INTEGER);
        """)
        conn.executemany("INSERT INTO messages VALUES (?, 'assistant', ?, '1', NULL, 's', 1)", [(i, f"reply {i}") for i in range(1, 151)])
        conn.commit()
        conn.close()
        self.bridge = server.BridgeServer(token="t", port=0, session_key_override="", inject=lambda *_: True)
        self.bridge.binding = lambda: {"sessionKey": "session"}
        self.approval = None
        for name, value in (("_LONGPOLL_STEP", 0.02),):
            p = patch.object(server, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(data, "pending_approval", lambda sk: self.approval)
        p.start()
        self.addCleanup(p.stop)

    def add_row(self, row_id, delay):
        import threading

        def later():
            time.sleep(delay)
            conn = sqlite3.connect(self.home / "state.db")
            conn.execute("INSERT INTO messages VALUES (?, 'assistant', 'fresh', '2', NULL, 's', 1)", (row_id,))
            conn.commit()
            conn.close()

        t = threading.Thread(target=later)
        t.start()
        self.addCleanup(t.join)

    @staticmethod
    def never_holds():
        """The request answers without holding. Checked by the wait itself, not the clock, which a busy machine fails."""
        return patch.object(server.changes, "wait", side_effect=AssertionError("the request was held"))

    def test_long_poll_returns_as_soon_as_a_row_lands(self):
        self.add_row(151, 0.15)
        started = time.monotonic()
        payload = self.bridge.live_transcript(150, wait=5, gen="0", approval="")
        # Well before the 5 s wait: the watcher wakes it within ~0.3 s, and on a busy machine the 2 s re-check does.
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual([m["id"] for m in payload["messages"]], [151])
        self.assertTrue(payload["longpoll"])
        self.assertIsNone(payload["approval"])

    def test_long_poll_returns_on_a_new_approval_and_times_out_quietly(self):
        with patch.object(server, "_LONGPOLL_MAX", 0.3):
            started = time.monotonic()
            quiet = self.bridge.live_transcript(150, wait=5, gen="0", approval="")
            self.assertGreaterEqual(time.monotonic() - started, 0.25)
            self.assertEqual(quiet["messages"], [])
            self.approval = {"requestId": "r1", "command": "git push"}
            with self.never_holds():
                asked = self.bridge.live_transcript(150, wait=5, gen="0", approval="")
            self.assertEqual(asked["approval"]["requestId"], "r1")

    def test_change_or_detach_during_poll_never_returns_old_chat_or_approval(self):
        for key, bound in (("other", True), ("session", False), ("", False)):
            with self.subTest(key=key, bound=bound):
                current = {"sessionKey": "session", "bound": True}
                self.bridge.binding = lambda current=current: dict(current)
                self.approval = None

                def switch(*args, key=key, bound=bound, current=current):
                    self.approval = {"requestId": "old", "command": "private-command"}
                    current.update(sessionKey=key, bound=bound)
                    return 1

                with patch.object(server.changes, "wait", switch):
                    page = self.bridge.live_transcript(150, wait=2, gen="0", approval="")
                self.assertTrue(page["reset"] and page["rebind"])
                self.assertEqual(page["messages"], [])
                self.assertIsNone(page["approval"])
                self.assertNotIn("private-command", json.dumps(page))

    def test_an_empty_conversation_holds_until_the_first_row(self):
        # A fresh install has no rows, so the dashboard asks with after=0. That used to answer at
        # once and turn the long-poll into a tight loop.
        conn = sqlite3.connect(self.home / "state.db")
        conn.execute("DELETE FROM messages")
        conn.commit()
        conn.close()
        with patch.object(server, "_LONGPOLL_MAX", 0.3):
            started = time.monotonic()
            quiet = self.bridge.live_transcript(0, wait=5, gen="0", approval="")
            self.assertGreaterEqual(time.monotonic() - started, 0.25)
            self.assertEqual(quiet["messages"], [])
        self.add_row(1, 0.1)
        first = self.bridge.live_transcript(0, wait=5, gen="0", approval="")
        self.assertEqual([m["id"] for m in first["messages"]], [1])

    def test_with_rows_and_after_zero_it_answers_at_once(self):
        with self.never_holds():
            payload = self.bridge.live_transcript(0, wait=5, gen="0", approval="")
        self.assertEqual(len(payload["messages"]), 120)

    def test_without_wait_it_answers_at_once(self):
        with self.never_holds():
            self.bridge.live_transcript(150)

    def test_load_earlier_pages_back_until_the_start(self):
        first = self.bridge.live_transcript(0)
        self.assertEqual(first["messages"][0]["id"], 31)  # the latest 120
        page = self.bridge.live_transcript(0, before=31)
        self.assertEqual([m["id"] for m in page["messages"]], list(range(1, 31)))
        self.assertFalse(page["more"])
        conn = sqlite3.connect(self.home / "state.db")
        conn.executemany("INSERT INTO messages VALUES (?, 'assistant', 'old', '0', NULL, 's', 1)", [(i,) for i in range(-400, 0)])
        conn.commit()
        conn.close()
        page = self.bridge.live_transcript(0, before=31)
        self.assertEqual(len(page["messages"]), 60)
        self.assertTrue(page["more"])
        self.assertEqual(page["cursor"], page["messages"][0]["id"])

    def test_load_earlier_reads_history_archived_by_compaction(self):
        # Rows -20..-11 were archived by an older compaction whose marker is -10; -9..-8 are its copies
        # of -12..-11 (stamped at the marker's time), -7 is genuinely new. All archived (active = 0).
        conn = sqlite3.connect(self.home / "state.db")
        conn.executemany("INSERT INTO messages VALUES (?, 'assistant', ?, '100', NULL, 's', 0)", [(i, f"old {i}") for i in range(-20, -10)])
        conn.execute("INSERT INTO messages VALUES (-10, 'user', '[CONTEXT COMPACTION] summary', '200', NULL, 's', 0)")
        conn.executemany("INSERT INTO messages VALUES (?, 'assistant', ?, '200', NULL, 's', 0)", [(-9, "old -12"), (-8, "old -11")])
        conn.execute("INSERT INTO messages VALUES (-7, 'assistant', 'after the old compaction', '300', NULL, 's', 0)")
        conn.commit()
        conn.close()
        page = self.bridge.live_transcript(0, before=1)
        by_id = {m["id"]: m for m in page["messages"]}
        self.assertIn(-20, by_id)  # archived history is readable
        self.assertTrue(by_id[-9].get("replay") and by_id[-8].get("replay"))  # that compaction's copies
        self.assertFalse(by_id[-7].get("replay"))
        self.assertFalse(by_id[-12].get("replay"))
        self.assertFalse(page["more"])

    def test_load_earlier_cursor_moves_past_rows_it_filters(self):
        conn = sqlite3.connect(self.home / "state.db")
        conn.executemany("INSERT INTO messages VALUES (?, 'session_meta', 'x', '1', NULL, 's', 1)", [(i,) for i in range(-500, 0)])
        conn.commit()
        conn.close()
        page = self.bridge.live_transcript(0, before=1)
        self.assertEqual(page["messages"], [])
        self.assertTrue(page["more"])
        self.assertLess(page["cursor"], 1)  # the next page starts below what was read, not at `before` again

    def test_binding_is_cached_briefly(self):
        fresh = server.BridgeServer(token="t", port=0, session_key_override="", inject=lambda *_: True)
        calls = []
        with patch.object(data, "resolve_session_key", lambda *a, **k: calls.append(1) or {"sessionKey": "session"}):
            fresh.binding()
            fresh.binding()["sessionKey"] = "mutated"  # callers get a copy
            self.assertEqual(fresh.binding()["sessionKey"], "session")
            self.assertEqual(len(calls), 1)
            with patch.object(server, "_BINDING_TTL", 0):
                fresh.binding()
            self.assertEqual(len(calls), 2)

    def test_send_ids_are_remembered_for_a_day(self):
        self.assertGreaterEqual(server._SEND_ID_TTL, 24 * 60 * 60)


class YamlCacheTests(unittest.TestCase):
    def test_a_rewrite_that_keeps_the_timestamp_is_still_read_fresh(self):
        # Windows' clock moves in ~15 ms steps: a quick rewrite can keep the file's timestamp.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.yaml"
            path.write_text("title: nova\n", encoding="utf-8")
            stamp = path.stat().st_mtime_ns
            self.assertEqual(data.load_yaml(path), {"title": "nova"})
            path.write_text("title: Nova - Planner\n", encoding="utf-8")
            os.utime(path, ns=(stamp, stamp))  # same timestamp, different content
            self.assertEqual(data.load_yaml(path), {"title": "Nova - Planner"})
            path.write_text("title: Nova - Writer\n", encoding="utf-8")  # the same size this time
            os.utime(path, ns=(stamp, stamp))
            data.forget_yaml(path)  # what the bridge's own writers do
            self.assertEqual(data.load_yaml(path), {"title": "Nova - Writer"})


class BridgeLogFileTests(unittest.TestCase):
    def test_attaches_one_rotating_file_in_the_profile(self):
        plugin = importlib.import_module("test_bridge_plugin.__init__")
        with tempfile.TemporaryDirectory() as home:
            first = plugin.attach_log_file(home)
            try:
                self.assertIsNotNone(first)
                self.assertIsNone(plugin.attach_log_file(home))  # once per process
                plugin.logger.warning("bridge log check")
                first.flush()
                text = (Path(home) / "logs" / "chief-bridge.log").read_text(encoding="utf-8")
                self.assertIn("bridge log check", text)
                self.assertEqual(first.maxBytes, plugin.LOG_BYTES)
            finally:
                plugin.logger.removeHandler(first)
                first.close()


class ReportDraftTests(unittest.TestCase):
    """The flag under a reply: recent errors (secrets blanked) and the chief's summary for the developer."""

    def setUp(self):
        self.report = importlib.import_module("test_bridge_plugin.report")

    def test_secrets_are_blanked(self):
        r = self.report.redact
        self.assertEqual(r("call failed: api_key=abc123def456 at x"), "call failed: [hidden] at x")
        self.assertNotIn("sk-ABCDEFGH1234", r("using sk-ABCDEFGH1234 now"))
        self.assertNotIn("eyJabc.def", r("Authorization: Bearer eyJabc.defghij"))
        self.assertEqual(r("nothing secret here"), "nothing secret here")

    def test_recent_errors_only_and_newest_last(self):
        now = time.mktime(time.strptime("2026-10-04 12:00:00", "%Y-%m-%d %H:%M:%S"))
        with tempfile.TemporaryDirectory() as home:
            logs = Path(home) / "logs"
            logs.mkdir()
            (logs / "errors.log").write_text(
                "\n".join(
                    [
                        "2026-10-04 08:00:00,1 ERROR old: three hours before the report",
                        "2026-10-04 11:50:00,1 INFO fine: not an error",
                        "2026-10-04 11:55:00,1 ERROR transcript: timed out token=abcd1234efgh",
                        "2026-10-04 11:58:00,1 ERROR model: rate limited",
                        "  a continuation line without a time",
                    ]
                ),
                encoding="utf-8",
            )
            errors = self.report.recent_errors(Path(home), now=now)
        self.assertEqual(len(errors), 2)
        self.assertIn("timed out [hidden]", errors[0])
        self.assertIn("rate limited", errors[1])

    def test_without_a_model_the_facts_go_alone(self):
        with patch.object(self.report.providers, "status", lambda: {}), patch.object(self.report, "recent_errors", lambda: ["e1"]):
            out = self.report.draft("The reply", "My question")
        self.assertEqual((out["ok"], out["summary"], out["errors"]), (True, "", ["e1"]))
        self.assertIn("model", out["summaryError"])


class CriticalFactsSectionTests(unittest.TestCase):
    def test_every_chief_process_gives_the_facts_once_and_an_older_hermes_is_tolerated(self):
        plugin = importlib.import_module("test_bridge_plugin.__init__")
        second_brain = importlib.import_module("test_bridge_plugin.second_brain")
        sections = {}

        def add(id, content, max_chars):
            if id in sections:
                raise ValueError("already registered")
            sections[id] = (content, max_chars)

        ctx = types.SimpleNamespace(register_system_prompt_section=add)
        with patch.object(second_brain, "facts_prompt", lambda: "- **Owner:** Ada"):
            plugin._register_facts(ctx)
            plugin._register_facts(ctx)  # a second register() in the same process
            content, limit = sections["chief-critical-facts"]
            self.assertEqual(content({}), "- **Owner:** Ada")
        self.assertEqual(limit, second_brain.FACTS_PROMPT_MAX)
        plugin._register_facts(types.SimpleNamespace())  # no such API: a warning, never a failure


if __name__ == "__main__":
    unittest.main()


class DraftPathTests(LivePathTests):
    """The reply as it's written rides the long-poll (chat_state.record_draft / server.live_transcript)."""

    def test_a_draft_frame_wakes_the_poll_and_the_turn_s_end_clears_it(self):
        chat_state = importlib.import_module("test_bridge_plugin.chat_state")
        changes = importlib.import_module("test_bridge_plugin.changes")
        self.addCleanup(chat_state.clear_draft, "owner")
        working = patch.object(self.bridge, "generating", lambda sk: True)
        working.start()
        self.addCleanup(working.stop)
        import threading

        def frame():
            time.sleep(0.15)
            chat_state.record_draft("owner", 3, "Here is ▉")
            changes.bump("draft")

        t = threading.Thread(target=frame)
        t.start()
        self.addCleanup(t.join)
        started = time.monotonic()
        payload = self.bridge.live_transcript(150, wait=5, gen="1", approval="", draft="")
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(payload["draft"], {"id": 3, "text": "Here is", "at": payload["draft"]["at"]})
        self.assertEqual(payload["draftSig"], "3:1")
        # The same frame holds the poll; a caller that doesn't track drafts (an older dashboard) isn't woken by one.
        with patch.object(server, "_LONGPOLL_MAX", 0.3):
            started = time.monotonic()
            self.bridge.live_transcript(150, wait=5, gen="1", approval="", draft="3:1")
            self.assertGreaterEqual(time.monotonic() - started, 0.25)
        # The turn ends: the draft goes with it, whatever was left.
        working.stop()
        ended = self.bridge.live_transcript(150)
        self.assertIsNone(ended["draft"])
        self.assertEqual(ended["draftSig"], "")
        self.assertIsNone(chat_state.draft("owner"))


class FleetVaultRouteTests(unittest.TestCase):
    """POST /fleet/vault strictly requires owner_confirmed=True and routes to role_packs.set_vault_access."""

    def _post(self, bridge, payload: dict) -> dict:
        handler_class = server._make_handler(bridge)
        raw = json.dumps(payload).encode("utf-8")
        h = object.__new__(handler_class)
        h.path, h.command, h.client_address = "/fleet/vault", "POST", ("127.0.0.1", 1)
        h.headers = {"Content-Length": str(len(raw)), "Authorization": "Bearer test"}
        h.rfile = types.SimpleNamespace(read=lambda n: raw[:n])
        out: dict = {}
        h._reject = lambda code, msg: out.update(code=code, body={"ok": False, "error": msg})
        h._json = lambda body, code=200: out.update(code=code, body=body)
        h._log_action = lambda *a, **kw: None
        h.do_POST()
        return out

    def test_route_refuses_without_owner_confirmed_true_and_accepts_confirmed_request(self):
        bridge = server.BridgeServer(token="test", port=0, session_key_override="", inject=lambda *_: False)
        role_packs = importlib.import_module("test_bridge_plugin.role_packs")
        calls: list[tuple] = []

        def fake_set(profile: str, level: str, *, owner_confirmed: bool = False):
            calls.append((profile, level, owner_confirmed))
            if profile == "legacy":
                raise role_packs.RolePackError("This helper has no role pack record, so its Second Brain access stays as it is.")
            return {"ok": True, "vault": level, "setup": {"vault": level, "vaultConfigured": True}}

        with patch.object(role_packs, "set_vault_access", fake_set):
            for bad_body in (
                {"profile": "nova", "level": "read"},
                {"profile": "nova", "level": "read", "owner_confirmed": False},
                {"profile": "nova", "level": "read", "owner_confirmed": "true"},
                {"profile": "nova", "level": "read", "owner_confirmed": 1},
            ):
                with self.subTest(body=bad_body):
                    res = self._post(bridge, bad_body)
                    self.assertEqual(res["code"], 403)
                    self.assertFalse(res["body"]["ok"])
            self.assertEqual(calls, [], "unconfirmed requests must never reach set_vault_access")

            ok_profile = self._post(bridge, {"profile": "nova", "level": "write", "owner_confirmed": True})
            self.assertEqual(ok_profile["code"], 200)
            self.assertEqual(ok_profile["body"], {"ok": True, "vault": "write", "setup": {"vault": "write", "vaultConfigured": True}})

            ok_id = self._post(bridge, {"id": "nova", "level": "read", "owner_confirmed": True})
            self.assertEqual(ok_id["code"], 200)
            self.assertEqual(ok_id["body"]["vault"], "read")

            refused = self._post(bridge, {"profile": "legacy", "level": "read", "owner_confirmed": True})
            self.assertEqual(refused["code"], 200)
            self.assertFalse(refused["body"]["ok"])
            self.assertIn("no role pack record", refused["body"]["error"])

        self.assertEqual(calls, [("nova", "write", True), ("nova", "read", True), ("legacy", "read", True)])
