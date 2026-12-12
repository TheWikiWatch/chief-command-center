"""Exercise real SQLite URI handling, without touching a profile or external data."""

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from chief_backup import archive
finally:
    sys.path.pop(0)


class SnapshotUris(unittest.TestCase):
    def test_literal_hash_percent_and_unicode_load_the_right_wal(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i, name in enumerate(("user #1", "literal%23", "plain space", "tést")):
                with self.subTest(folder=name):
                    source = Path(tmp) / name / "state.db"
                    source.parent.mkdir()
                    target = Path(tmp) / f"snapshot-{i}.db"
                    with closing(sqlite3.connect(source)) as live:
                        live.execute("PRAGMA journal_mode=WAL")
                        live.execute("CREATE TABLE fixture(data)")
                        live.execute("INSERT INTO fixture VALUES (?)", (i,))
                        live.commit()
                        archive._copy_sqlite(source, target)
                    with closing(sqlite3.connect(target)) as copied:
                        self.assertEqual(copied.execute("SELECT data FROM fixture").fetchall(), [(i,)])

    def test_read_only_uri_does_not_create_a_missing_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "missing#file.db"
            with self.assertRaises(sqlite3.OperationalError):
                archive._copy_sqlite(source, Path(tmp) / "snapshot.db")
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
