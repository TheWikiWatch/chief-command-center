"""A literal '#' or percent escape in a profile name must not change the database or drop mode=ro."""

from contextlib import closing
import importlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import test_bridge  # noqa: F401  (isolated plugin imports and Hermes stand-ins)

changes = importlib.import_module("test_bridge_plugin.changes")
chat = importlib.import_module("test_bridge_plugin.chat_state")
data = importlib.import_module("test_bridge_plugin.data")
threads = importlib.import_module("test_bridge_plugin.threads")
usage = importlib.import_module("test_bridge_plugin.usage")


class SqlitePaths(unittest.TestCase):
    def test_profile_readers_use_the_exact_file_and_remain_read_only(self):
        for name in ("team#local", "team%20local"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                home = root / name
                home.mkdir()
                with closing(sqlite3.connect(home / "state.db")) as db:
                    db.executescript("""
                        CREATE TABLE sessions(id, session_key, source, title, started_at, ended_at,
                            last_activity_at, message_count, model, input_tokens, output_tokens,
                            cache_read_tokens, cache_write_tokens, reasoning_tokens, api_call_count,
                            estimated_cost_usd, actual_cost_usd, cost_status);
                        INSERT INTO sessions(id, session_key, source, title, started_at, last_activity_at, input_tokens)
                            VALUES ('s', 'key', 'command_center', 'Saved chat', 10, 20, 42);
                        CREATE TABLE messages(id, session_id, role, content, timestamp REAL, active, tool_calls);
                        INSERT INTO messages VALUES (1,'s','user','hello',10,1,NULL), (2,'s','assistant','reply',20,1,NULL);
                    """)
                with closing(sqlite3.connect(home / "kanban.db")) as db:
                    db.executescript("""
                        CREATE TABLE task_runs(id, task_id, profile, worker_pid, started_at, last_heartbeat_at, ended_at);
                        CREATE TABLE tasks(id, assignee, title, status, updated_at);
                        INSERT INTO tasks VALUES (7, 'ada', 'Review', 'blocked', 10);
                    """)

                with (
                    patch.object(data, "chief_home", return_value=home),
                    patch.object(data, "install_root", return_value=home),
                    patch.object(chat, "chief_home", return_value=home),
                    patch.object(threads, "chief_home", return_value=home),
                    patch.object(sqlite3, "connect", wraps=sqlite3.connect) as connect,
                ):
                    self.assertEqual(data._session_keys_from_db(), ["key"])
                    self.assertEqual(data.work_status()["jobs"]["ada"]["taskId"], 7)
                    self.assertTrue(data.has_rows_before("key", 2))
                    self.assertEqual(threads._sessions("key")[0]["title"], "Saved chat")
                    self.assertEqual(chat._reply_texts("key", 0)[0], ["reply"])
                    self.assertEqual(chat.activity("key", True)["since"], 10)
                    self.assertEqual(usage._rows(home)[0]["input"], 42)
                    self.assertEqual(sum(usage._replies(home, ["s"])["s"].values()), 1)
                    for call in connect.call_args_list:
                        self.assertTrue(call.kwargs["uri"])
                        self.assertTrue(call.args[0].endswith("?mode=ro"))
                self.assertEqual(list(root.iterdir()), [home], "URI fragments must not leave a stray file")

    def test_change_watcher_observes_the_intended_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "team%20local#1"
            home.mkdir()
            db = home / "state.db"
            with closing(sqlite3.connect(db)) as writer:
                writer.execute("CREATE TABLE messages(id)")
                watcher = changes.Watcher(lambda: [db])

                def ticks():
                    yield False
                    writer.execute("INSERT INTO messages VALUES (1)")
                    writer.commit()
                    yield False
                    yield True

                with patch.object(watcher._stop, "wait", side_effect=ticks()), patch.object(changes, "bump") as bump:
                    watcher._run()
                    bump.assert_called_once_with("state.db")
            self.assertEqual(list(home.parent.iterdir()), [home])
