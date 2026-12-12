"""Phone-alert identity (VAPID key pair) and the list of subscribed devices, in the chief profile.

File names match the Command Center platform plugin that used to own them, so an existing install's
key pair — and with it every phone that already subscribed — carries over unchanged:

- command_center_vapid.json                   {"publicKey": <base64url P-256 point>, "private_pem": <PEM>}
- command_center_push_subscriptions.json      {"subscriptions": [{endpoint, keys: {p256dh, auth}}, ...]}

Only explicit device enrollment can create a key pair.
"""

from __future__ import annotations

import json
import os
import threading
import tempfile
import re
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from . import data
from .webpush import b64url_decode, b64url_encode

_lock = threading.RLock()


def vapid_path() -> Path:
    return data.chief_home() / "command_center_vapid.json"


def subs_path() -> Path:
    return data.chief_home() / "command_center_push_subscriptions.json"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False, dir=path.parent) as f:
        tmp = Path(f.name)
        try:
            f.write(text)
            f.close()
            os.replace(tmp, path)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)


def load_vapid() -> dict[str, str] | None:
    try:
        data = json.loads(vapid_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("private_pem") or not data.get("publicKey"):
        return None
    return {"publicKey": str(data["publicKey"]), "private_pem": str(data["private_pem"])}


def ensure_vapid() -> dict[str, str]:
    """The key pair, created (once) if this install has none."""
    with _lock:
        existing = load_vapid()
        if existing:
            return existing
        # Never silently replace an existing or unreadable identity or orphan paired devices.
        if vapid_path().exists() or load_subs():
            raise ValueError("Alert keys need repair.")
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode("ascii")
        public = b64url_encode(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
        record = {"publicKey": public, "private_pem": pem}
        _atomic_write(vapid_path(), json.dumps(record, indent=2))
        return record


def public_status(*, create: bool = False) -> dict:
    with _lock:
        record = ensure_vapid() if create else load_vapid()
        if record:
            key = private_key()
            encoded = b64url_encode(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
            if encoded != record["publicKey"]:
                raise ValueError("Alert key mismatch.")
            return {"ok": True, "publicKey": encoded, "canCreate": True}
        if vapid_path().exists() or load_subs():
            raise ValueError("Alert keys need repair.")
        return {"ok": True, "publicKey": "", "canCreate": True}


def public_key() -> str:
    return ensure_vapid()["publicKey"]


def private_key() -> ec.EllipticCurvePrivateKey:
    vapid = load_vapid()
    if not vapid:
        raise FileNotFoundError("no VAPID key pair")
    key = serialization.load_pem_private_key(vapid["private_pem"].encode("ascii"), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("VAPID key is not an EC key")
    return key


def _subscription_file() -> dict:
    try:
        record = json.loads(subs_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"subscriptions": []}
    subs = record.get("subscriptions") if isinstance(record, dict) else None
    if not isinstance(subs, list) or not all(isinstance(sub, dict) and isinstance(sub.get("endpoint"), str) for sub in subs):
        raise ValueError("Alert subscriptions need repair.")
    return record


def load_subs() -> list[dict[str, Any]]:
    with _lock:
        return _subscription_file()["subscriptions"]


def save_subs(subs: list[dict[str, Any]]) -> None:
    with _lock:
        record = _subscription_file()
        record["subscriptions"] = subs
        _atomic_write(subs_path(), json.dumps(record, indent=2))


def prune_expired(expired: list[dict]) -> None:
    """An old transport error must not remove a freshly replaced subscription."""
    with _lock:
        current = load_subs()
        kept = [sub for sub in current if sub not in expired]
        if kept != current:
            save_subs(kept)


# The push services browsers use (Chrome/Edge/Android, Firefox, Safari/iOS, Windows). A subscription naming any
# other host would make the bridge post to it.
_PUSH_HOSTS = ("fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com")


def push_endpoint_ok(endpoint: object) -> bool:
    from urllib.parse import urlsplit

    if not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 4096 or not endpoint.isascii():
        return False
    if "\\" in endpoint or "#" in endpoint or any(ord(c) < 33 or ord(c) == 127 for c in endpoint):
        return False
    try:
        url = urlsplit(endpoint)
        host = (url.hostname or "").lower()
        if (
            url.scheme != "https"
            or not url.path.strip("/")
            or url.username is not None
            or url.password is not None
            or url.port not in (None, 443)
            or not re.fullmatch(r"[a-z0-9.-]+", host)
        ):
            return False
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in _PUSH_HOSTS)


def valid_subscription(sub: dict) -> bool:
    if not isinstance(sub, dict) or not push_endpoint_ok(sub.get("endpoint")):
        return False
    keys = sub.get("keys")
    if not isinstance(keys, dict):
        return False
    for name in ("auth", "p256dh"):
        value = keys.get(name)
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,90}={0,2}", value):
            return False
    try:
        public = b64url_decode(keys["p256dh"])
        if len(public) != 65 or len(b64url_decode(keys["auth"])) != 16:
            return False
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)
        return True
    except ValueError:
        return False


def upsert_subscription(sub: dict[str, Any]) -> dict[str, Any]:
    if not valid_subscription(sub):
        return {"ok": False, "error": "Invalid browser alert subscription."}
    endpoint = sub["endpoint"]
    expires = sub.get("expirationTime")
    item = {
        "endpoint": endpoint,
        "keys": {k: sub["keys"][k] for k in ("auth", "p256dh")},
        "expirationTime": expires if type(expires) in (int, float) else None,
    }
    with _lock:
        if not public_status().get("publicKey"):
            return {"ok": False, "error": "Set up phone alerts first."}
        subs = [s for s in load_subs() if s.get("endpoint") != endpoint]
        subs.append(item)
        save_subs(subs)
        return {"ok": True, "count": len(subs)}


def remove_subscription(endpoint: str) -> dict[str, Any]:
    endpoint = (endpoint or "").strip()
    with _lock:
        before = load_subs()
        subs = [s for s in before if s.get("endpoint") != endpoint]
        if len(subs) != len(before):
            save_subs(subs)
        return {"ok": True, "removed": len(before) - len(subs), "count": len(subs)}
