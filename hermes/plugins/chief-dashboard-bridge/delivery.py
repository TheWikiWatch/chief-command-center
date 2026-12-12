"""Bridge-owned delivery receipts. Never put conversation data in the journal."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from collections.abc import Callable

# Allow the full 24h browser retry window plus upload time and clock skew.
_TTL = 25 * 60 * 60
_UNCERTAIN = "Delivery is unconfirmed. Check the conversation before sending again."


def uncertain() -> dict:
    return {"ok": False, "uncertain": True, "error": _UNCERTAIN}


def deliver(home: Path, owner: str, thread: str, client_id: str, text: str, attachments: list, send: Callable[[], dict]) -> dict:
    if not client_id:
        return send()
    if len(client_id) > 256:
        return {"ok": False, "error": "Invalid send ID."}
    scope = json.dumps([owner, thread, client_id], separators=(",", ":")).encode()
    key = hashlib.sha256(scope).hexdigest()
    signature = hashlib.sha256(scope)
    for part in json.JSONEncoder(sort_keys=True, separators=(",", ":")).iterencode([text, attachments]):
        signature.update(part.encode())
    fingerprint = signature.hexdigest()
    now = time.time()
    admitted = False
    try:
        with closing(sqlite3.connect(home / "chief-command-center-receipts.db", timeout=2)) as db:
            # Commit the reservation BEFORE invoking Hermes. A crash in the gap between
            # admission and confirmation must not silently repeat a side-effecting turn.
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, at REAL, accepted INTEGER, fingerprint TEXT)")
                db.execute("DELETE FROM receipts WHERE at < ?", (now - _TTL,))
                if not db.execute("INSERT OR IGNORE INTO receipts VALUES (?, ?, 0, ?)", (key, now, fingerprint)).rowcount:
                    accepted, previous = db.execute("SELECT accepted, fingerprint FROM receipts WHERE id=?", (key,)).fetchone()
                    if previous != fingerprint:
                        return {"ok": False, "error": "That send ID was already used for another message."}
                    if accepted:
                        return {"ok": True, "accepted": True, "duplicate": True}
                    return uncertain()

            admitted = True
            result = send()
            with db:
                if result.get("ok"):
                    db.execute("UPDATE receipts SET accepted=1 WHERE id=?", (key,))
                elif not result.get("uncertain"):
                    db.execute("DELETE FROM receipts WHERE id=?", (key,))
            return result
    except Exception:
        logging.getLogger("chief-dashboard-bridge").warning("Could not complete dashboard delivery")
        return uncertain() if admitted else {"ok": False, "error": "Delivery receipts unavailable. Nothing was sent."}
