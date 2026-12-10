"""Copernicus key kept by the server: admin updates, encrypted storage and health record.

An admin can replace the Copernicus key from the Admin page without editing files or
restarting. The secret is encrypted (Fernet: AES + HMAC) before it reaches the
database and is never returned to any client or written to logs; only the
client id's last 4 characters are shown. The encryption key comes from
SATQUERY_SECRET_KEY, or, on a local install only, from a generated file
backend/data/.satquery_secret (mode 600). Hosted deploys must set
SATQUERY_SECRET_KEY, otherwise in-app key updates stay switched off.

Also stored (not secret): when the key last worked, the last failure and an
optional expiry date the admin types in, used for a reminder 14 days ahead.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
from datetime import date, datetime, timezone

from cryptography.fernet import Fernet, InvalidToken

from . import accounts
from .config import get_settings

KEY_NAME = "copernicus_key"
STATUS_NAME = "copernicus_status"
REMIND_DAYS = 14
_lock = threading.Lock()
_cache: dict = {}


def _fernet() -> Fernet | None:
    secret = os.environ.get("SATQUERY_SECRET_KEY", "").strip()
    if not secret:
        if get_settings().hosted:
            return None
        path = accounts.db_path().parent / ".satquery_secret"
        try:
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as handle:
                    handle.write(Fernet.generate_key().decode())
            secret = path.read_text().strip()
        except OSError:
            return None
    # Any passphrase works: derive a proper 32-byte Fernet key from it.
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def updates_enabled() -> bool:
    return _fernet() is not None


def _read(name: str) -> str | None:
    with accounts.connect() as db:
        row = db.execute("SELECT value FROM app_settings WHERE name = ?", (name,)).fetchone()
    return row["value"] if row else None


def _write(name: str, value: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with accounts.connect() as db:
        db.execute("DELETE FROM app_settings WHERE name = ?", (name,))
        db.execute("INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)", (name, value, now))


def stored_credentials() -> tuple[str, str] | None:
    """(client id, secret) saved from the Admin page, or None (then .env settings are used)."""
    if "credentials" in _cache:
        return _cache["credentials"]
    value = None
    try:
        raw = _read(KEY_NAME)
        fernet = _fernet()
        if raw and fernet:
            data = json.loads(fernet.decrypt(raw.encode()))
            value = (data["client_id"], data["client_secret"])
    except (InvalidToken, ValueError, KeyError, TypeError, OSError):
        value = None  # unreadable (encryption key changed): fall back to .env settings
    _cache["credentials"] = value
    return value


def save_credentials(client_id: str, client_secret: str, expires_on: date | None) -> None:
    fernet = _fernet()
    if fernet is None:
        raise RuntimeError("SATQUERY_SECRET_KEY is not set")
    token = fernet.encrypt(json.dumps({"client_id": client_id, "client_secret": client_secret}).encode())
    with _lock:
        _write(KEY_NAME, token.decode())
        status = read_status()
        status.update(
            expires_on=expires_on.isoformat() if expires_on else None,
            updated_at=datetime.now(timezone.utc).isoformat(),
            source="admin",
        )
        _write(STATUS_NAME, json.dumps(status))
        _cache.clear()


def read_status() -> dict:
    if "status" in _cache:
        return dict(_cache["status"])
    try:
        status = json.loads(_read(STATUS_NAME) or "{}")
    except Exception:
        status = {}
    _cache["status"] = status
    return dict(status)


def set_expiry(expires_on: date | None) -> None:
    with _lock:
        status = read_status()
        status["expires_on"] = expires_on.isoformat() if expires_on else None
        _write(STATUS_NAME, json.dumps(status))
        _cache.pop("status", None)


def record(ok: bool, state: str = "ok") -> None:
    """Remember the last success / failure of a Copernicus sign-in (never the key itself)."""
    try:
        with _lock:
            status = read_status()
            now = datetime.now(timezone.utc).isoformat()
            if ok:
                status["last_success"] = now
            else:
                status["last_failure"] = now
                status["last_failure_state"] = state
            _write(STATUS_NAME, json.dumps(status))
            _cache.pop("status", None)
    except Exception:
        pass  # the health record must never break a satellite request


def record_processing(ok: bool, state: str = "ok") -> None:
    """Count this month's processing calls and remember when processing was last refused for quota."""
    try:
        with _lock:
            status = read_status()
            now = datetime.now(timezone.utc)
            month = now.strftime("%Y-%m")
            if status.get("processing_month") != month:
                status.update(processing_month=month, processing_calls=0, processing_refused=0)
                status.pop("quota_blocked_at", None)
            status["processing_calls"] = int(status.get("processing_calls", 0)) + 1
            if ok:
                status["last_processing_ok"] = now.isoformat()
                status.pop("quota_blocked_at", None)
            else:
                status["processing_refused"] = int(status.get("processing_refused", 0)) + 1
                status["last_processing_error"] = state
                if state == "quota":
                    status["quota_blocked_at"] = now.isoformat()
            _write(STATUS_NAME, json.dumps(status))
            _cache.pop("status", None)
    except Exception:
        pass


def quota_blocked(status: dict, now: datetime | None = None) -> bool:
    """True when processing was refused for quota this month and has not worked since."""
    blocked = status.get("quota_blocked_at")
    if not blocked:
        return False
    now = now or datetime.now(timezone.utc)
    return blocked[:7] == now.strftime("%Y-%m")


def expiry_warning(status: dict, today: date | None = None) -> tuple[int | None, str | None]:
    """(days left, reminder text) when an expiry date is set and is 14 days away or less."""
    raw = status.get("expires_on")
    if not raw:
        return None, None
    try:
        left = (date.fromisoformat(raw) - (today or date.today())).days
    except ValueError:
        return None, None
    if left < 0:
        return left, (
            f"The Copernicus key expired on {raw}. Satellite runs will fail until an admin adds a new key "
            "on the Admin page."
        )
    if left <= REMIND_DAYS:
        return left, (
            f"The Copernicus key expires in {left} day{'s' if left != 1 else ''} ({raw}). An admin should create "
            "a new key and save it on the Admin page."
        )
    return left, None


def mask_id(client_id: str) -> str:
    return ("…" + client_id[-4:]) if client_id else ""


def clear_cache() -> None:
    _cache.clear()
