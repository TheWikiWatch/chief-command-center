"""The chat adapter delivers a reply's attachments (Hermes's default for a platform without them is a
"Couldn't deliver the image attachment" warning)."""

import asyncio
import importlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import test_bridge  # noqa: F401  (sets up the plugin package and Hermes stand-ins)

ROOT = Path(__file__).resolve().parents[2]


class _SendResult:
    def __init__(self, success=False, message_id=None, error=None):
        self.success, self.message_id, self.error = success, message_id, error


class _BaseAdapter:
    def __init__(self, config, platform):
        self.config, self.platform = config, platform

    async def send_image_file(self, *args, **kwargs):
        raise AssertionError("the fallback warning must not be reached")

    send_document = send_video = send_voice = send_image_file


def _gateway_stand_ins() -> dict[str, types.ModuleType]:
    """Just enough of Hermes's gateway package for the adapter module to import."""
    mods = {
        name: types.ModuleType(name)
        for name in ("gateway", "gateway.config", "gateway.platforms", "gateway.platforms._shared", "gateway.platforms.base", "gateway.platforms.event")
    }
    mods["gateway.config"].Platform = lambda value: value
    mods["gateway.config"].PlatformConfig = object
    mods["gateway.platforms._shared"].get_scoped_secret = lambda *a, **k: ""
    mods["gateway.platforms._shared"].seed_extra_from_env = lambda *a, **k: {}
    mods["gateway.platforms.base"].BasePlatformAdapter = _BaseAdapter
    mods["gateway.platforms.base"].SendResult = _SendResult
    mods["gateway.platforms.event"].MessageEvent = object
    mods["gateway.platforms.event"].MessageType = object
    return mods


class AdapterMediaTests(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "hermes/tests/.runtime"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        modules = patch.dict(sys.modules, _gateway_stand_ins())
        modules.start()
        self.addCleanup(modules.stop)
        sys.modules.pop("test_bridge_plugin.adapter", None)
        self.adapter_mod = importlib.import_module("test_bridge_plugin.adapter")
        self.addCleanup(sys.modules.pop, "test_bridge_plugin.adapter", None)
        outbox = importlib.import_module("test_bridge_plugin.outbox")
        self.outbox_file = Path(self.temp.name) / "outbox.jsonl"
        p = patch.object(outbox, "_outbox_path", return_value=self.outbox_file)
        p.start()
        self.addCleanup(p.stop)
        quiet = patch.object(self.adapter_mod, "_notify_phone")
        quiet.start()
        self.addCleanup(quiet.stop)

    def rows(self):
        return [json.loads(line) for line in self.outbox_file.read_text(encoding="utf-8").splitlines()]

    def test_approval_uses_the_authenticated_sheet_and_wakes_only_the_bound_chat(self):
        adapter = self.adapter_mod.CommandCenterAdapter.__new__(self.adapter_mod.CommandCenterAdapter)
        adapter.chat_id = "owner"
        prompt = types.SimpleNamespace(request_id="r1", session_key="key", chat_id="owner", command="a" * 10000)
        with patch.object(adapter, "session_key_for_chat", return_value="key"), patch.object(self.adapter_mod.changes, "bump") as bump:
            self.assertGreater(adapter._EA_CMD_BUDGET, len(prompt.command))
            result = asyncio.run(adapter._send_exec_approval_prompt(prompt))
            self.assertTrue(result.success)
            self.assertEqual(result.message_id, "approval-r1")
            for key, rid in [("other", "r1"), ("", "r1"), ("key", "")]:
                prompt.session_key, prompt.request_id = key, rid
                self.assertFalse(asyncio.run(adapter._send_exec_approval_prompt(prompt)).success)
            bump.assert_called_once_with("approval")
            self.adapter_mod._notify_phone.assert_not_called()
        self.assertFalse(self.outbox_file.exists())

    def test_cross_chat_cards_are_rejected_before_hermes_lifts_deny_only(self):
        adapter = self.adapter_mod.CommandCenterAdapter.__new__(self.adapter_mod.CommandCenterAdapter)
        with patch.object(adapter, "session_key_for_chat", return_value="owned"), patch.object(_BaseAdapter, "send_exec_approval", create=True) as base:
            result = asyncio.run(adapter.send_exec_approval("owner", "example", "foreign", request_id="id"))
            self.assertFalse(result.success)
            base.assert_not_called()

    def test_each_kind_of_attachment_becomes_a_media_line(self):
        adapter = self.adapter_mod.CommandCenterAdapter.__new__(self.adapter_mod.CommandCenterAdapter)
        adapter._broadcast, adapter.chat_id = None, "owner"
        image = str(Path(self.temp.name) / "pic.png")
        results = asyncio.run(self._send_all(adapter, image))
        self.assertTrue(all(r.success for r in results))
        self.assertEqual(
            [r["message"] for r in self.rows()],
            [f"A caption\nMEDIA:{image}", "MEDIA:/x/report.pdf", "MEDIA:/x/clip.mp4", "MEDIA:/x/note.ogg"],
        )

    async def _send_all(self, adapter, image):
        return [
            await adapter.send_image_file("owner", image, caption="A caption"),
            await adapter.send_document("owner", "/x/report.pdf", file_name="report.pdf"),
            await adapter.send_video("owner", "/x/clip.mp4"),
            await adapter.send_voice("owner", "/x/note.ogg", is_voice=True),
        ]

    def test_a_streamed_replys_linked_images_are_not_posted_again(self):
        adapter = self.adapter_mod.CommandCenterAdapter.__new__(self.adapter_mod.CommandCenterAdapter)
        adapter._broadcast, adapter.chat_id = None, "owner"
        sent = [
            asyncio.run(adapter.send_image("owner", "https://example.com/a.png", caption="A chart")),
            asyncio.run(adapter.send_animation("owner", "https://example.com/b.gif")),
        ]
        self.assertTrue(all(r.success for r in sent))
        self.assertFalse(self.outbox_file.exists() and self.outbox_file.read_text(encoding="utf-8").strip())

    def test_a_routine_keeps_its_attachments(self):
        with patch.object(self.adapter_mod.threading, "Thread"):
            result = asyncio.run(self.adapter_mod._standalone_send(None, "owner", "Daily sketch", media_files=[("/x/sketch.png", False)]))
        self.assertTrue(result["success"])
        self.assertEqual(self.rows()[0]["message"], "Daily sketch\nMEDIA:/x/sketch.png")

    def test_a_draft_frame_is_kept_and_the_final_reply_clears_it(self):
        chat_state = importlib.import_module("test_bridge_plugin.chat_state")
        self.addCleanup(chat_state.clear_draft, "owner")
        adapter = self.adapter_mod.CommandCenterAdapter.__new__(self.adapter_mod.CommandCenterAdapter)
        adapter._broadcast, adapter.chat_id = None, "owner"
        self.assertTrue(adapter.supports_draft_streaming(chat_type="dm"))
        frame = asyncio.run(adapter.send_draft("owner", 5, "Here is the plan ▉"))
        self.assertTrue(frame.success)
        self.assertEqual(chat_state.draft("owner")["text"], "Here is the plan")
        self.assertFalse(self.outbox_file.exists())  # a frame never reaches the outbox
        asyncio.run(adapter.send("owner", "Here is the plan: one, two."))
        # The final reply goes out as usual; the draft stays until the turn ends (server.live_transcript clears it).
        self.assertEqual(chat_state.draft("owner")["text"], "Here is the plan")
        self.assertEqual([r["message"] for r in self.rows()], ["Here is the plan: one, two."])


if __name__ == "__main__":
    unittest.main()
