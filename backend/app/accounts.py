"""User accounts, sessions and saved reports.

Storage: a local SQLite file by default (standard library only). When
DATABASE_URL is set (hosted deploys, e.g. Supabase), the same tables live in
PostgreSQL instead, because free hosts wipe local files on every restart.
Report pictures are stored in the database too (BLOB / BYTEA), so one
backup of the database holds everything.

* Passwords: scrypt (n=2^15, r=8, p=1) with a random 16-byte salt per user.
* Sessions: a random token in an HttpOnly, SameSite cookie; only its SHA-256
  is stored. Each session also has a CSRF token that the browser must echo in
  the X-CSRF-Token header on every POST/PUT/DELETE.
* Reports belong to one user; every query filters on user_id, so one user can
  never list, open, download or delete another user's report.

Create the local admin account with the CLI (the password is read from the
SATQUERY_ADMIN_PASSWORD environment variable or asked for interactively):

    python -m app.accounts create-admin --email admin@satquery.local
"""

import argparse
import base64
import binascii
import getpass
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import struct
import sys
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import get_settings

SESSION_COOKIE = "satquery_session"
CSRF_HEADER = "X-CSRF-Token"
SESSION_DAYS = 14
# "Keep me signed in" left empty: the browser forgets the cookie when it closes, and the server ends
# the session after this long even when the browser stays open (or restores its cookies).
SHORT_SESSION_HOURS = 12
EMAIL = re.compile(r"[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,63}\Z")
MIN_PASSWORD = 8
MAX_PASSWORD = 256
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024, "dklen": 32}
SCRYPT_PREFIX = "scrypt$32768$8$1$"
DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "satquery.sqlite3"
_schema_lock = threading.Lock()
_ready: set[str] = set()

# Failed sign-ins per (client, email) and per client, in a sliding window.
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES_PER_EMAIL = 5
LOGIN_MAX_FAILURES_PER_CLIENT = 20
_failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)


class AccountError(ValueError):
    """A user-facing account problem (bad input, wrong password, ...)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class _Row(dict):
    """A result row usable as row["name"] and row[0] (like sqlite3.Row)."""

    def __init__(self, names: list[str], values: tuple):
        super().__init__(zip(names, (bytes(v) if isinstance(v, memoryview) else v for v in values)))
        self._values = list(self.values())

    def __getitem__(self, key):
        return self._values[key] if isinstance(key, int) else super().__getitem__(key)


class _PgCursor:
    def __init__(self, cursor):
        self._cursor = cursor
        self.rowcount = cursor.rowcount

    def _rows(self, rows):
        names = [column.name for column in self._cursor.description or []]
        return [_Row(names, row) for row in rows]

    def fetchone(self):
        row = self._cursor.fetchone()
        return self._rows([row])[0] if row is not None else None

    def fetchall(self):
        return self._rows(self._cursor.fetchall())

    def __iter__(self):
        return iter(self.fetchall())


class _PgConnection:
    """Minimal sqlite3-style wrapper: "?" placeholders, execute/executemany."""

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql: str, params: tuple = ()):
        cursor = self._connection.cursor()
        cursor.execute(sql.replace("?", "%s"), params)
        return _PgCursor(cursor)

    def executemany(self, sql: str, rows: list):
        cursor = self._connection.cursor()
        if rows:
            cursor.executemany(sql.replace("?", "%s"), rows)
        return _PgCursor(cursor)


_pool = None
_pool_url = ""
_pool_lock = threading.Lock()
INTEGRITY_ERRORS: tuple[type[Exception], ...] = (sqlite3.IntegrityError,)
try:  # psycopg is only needed for hosted (Postgres) deploys.
    import psycopg
    from psycopg_pool import ConnectionPool

    INTEGRITY_ERRORS += (psycopg.IntegrityError,)
except ImportError:  # pragma: no cover - local installs without the driver
    psycopg = None
    ConnectionPool = None


def database_url() -> str:
    """The Postgres URL when one is configured, else ""."""
    url = get_settings().database_url
    return url.get_secret_value().strip() if url else ""


def using_postgres() -> bool:
    return bool(database_url())


def _postgres_pool():
    global _pool, _pool_url
    url = database_url()
    with _pool_lock:
        if _pool is None or _pool_url != url:
            if ConnectionPool is None:
                raise RuntimeError(
                    "DATABASE_URL is set but psycopg is not installed (pip install -r requirements.txt)"
                )
            if _pool is not None:
                _pool.close()
            # prepare_threshold=None: the Supabase pooler (PgBouncer, transaction
            # mode) does not support prepared statements.
            _pool = ConnectionPool(
                url,
                min_size=1,
                max_size=5,
                kwargs={"prepare_threshold": None, "connect_timeout": 10},
                check=ConnectionPool.check_connection,
                open=True,
            )
            _pool_url = url
    return _pool


def close_pool() -> None:
    """Close the Postgres connections (the next question opens new ones). Before a fork: see light_run.start."""
    global _pool, _pool_url
    with _pool_lock:
        pool, _pool, _pool_url = _pool, None, ""
        if pool is not None:
            pool.close()


_not_ours: list = []


def _after_fork_in_child() -> None:
    """A forked process must never talk on its parent's connection. The inherited pool is put aside, not closed:
    closing it (or letting Python delete it) would say goodbye to the database on the parent's line."""
    global _pool, _pool_url, _pool_lock, _schema_lock
    _not_ours.append(_pool)
    _pool, _pool_url = None, ""
    _pool_lock, _schema_lock = threading.Lock(), threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork_in_child)


def db_path() -> Path:
    """Where the accounts database lives (SATQUERY_DB_PATH overrides the default)."""
    configured = get_settings().satquery_db_path
    return Path(configured) if configured else DEFAULT_DB


@contextmanager
def connect():
    """Open the database (Postgres when DATABASE_URL is set, else SQLite), creating the schema on first use."""
    if using_postgres():
        with _postgres_pool().connection() as raw:  # commits on success, rolls back on error
            db = _PgConnection(raw)
            key = "postgres:" + _pool_url
            if key not in _ready:
                with _schema_lock:
                    _create_postgres_schema(db)
                    raw.commit()
                    _ready.add(key)
            yield db
        return
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        key = str(path.resolve())
        if key not in _ready:
            with _schema_lock:
                _create_schema(connection)
                try:
                    path.chmod(0o600)
                except OSError:
                    pass
                _ready.add(key)
        yield connection
        connection.commit()
    finally:
        connection.close()


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            csrf_token TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reports (
            id TEXT NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            module TEXT NOT NULL,
            question TEXT NOT NULL,
            area TEXT NOT NULL,
            answer TEXT NOT NULL,
            body TEXT NOT NULL,
            PRIMARY KEY (user_id, id)
        );
        CREATE TABLE IF NOT EXISTS report_images (
            user_id INTEGER NOT NULL,
            report_id TEXT NOT NULL,
            name TEXT NOT NULL,
            position INTEGER NOT NULL,
            mime TEXT NOT NULL,
            data BLOB NOT NULL,
            PRIMARY KEY (user_id, report_id, name),
            FOREIGN KEY (user_id, report_id) REFERENCES reports(user_id, id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS reports_by_user ON reports(user_id, created_at);
        CREATE TABLE IF NOT EXISTS app_settings (
            name TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )


POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    id TEXT NOT NULL,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    module TEXT NOT NULL,
    question TEXT NOT NULL,
    area TEXT NOT NULL,
    answer TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (user_id, id)
);
CREATE TABLE IF NOT EXISTS report_images (
    user_id BIGINT NOT NULL,
    report_id TEXT NOT NULL,
    name TEXT NOT NULL,
    position INTEGER NOT NULL,
    mime TEXT NOT NULL,
    data BYTEA NOT NULL,
    PRIMARY KEY (user_id, report_id, name),
    FOREIGN KEY (user_id, report_id) REFERENCES reports(user_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS reports_by_user ON reports(user_id, created_at);
CREATE TABLE IF NOT EXISTS app_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _create_postgres_schema(db: "_PgConnection") -> None:
    # Emails are always stored lower-case (_clean_email), so plain UNIQUE matches
    # SQLite's COLLATE NOCASE behaviour.
    for statement in POSTGRES_SCHEMA.split(";"):
        if statement.strip():
            db.execute(statement)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str, salt: str) -> str:
    """Strong, salted password hash (scrypt)."""
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **SCRYPT)
    return SCRYPT_PREFIX + digest.hex()


def _check_password(password: str) -> None:
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise AccountError(f"Use a password of {MIN_PASSWORD} to {MAX_PASSWORD} characters.")


def _clean_email(email: str) -> str:
    email = email.strip().lower()
    if not EMAIL.match(email):
        raise AccountError("Enter a valid email address.")
    return email


def public_user(row) -> dict:
    """User fields that are safe to send to the browser."""
    return {"id": row["id"], "email": row["email"], "is_admin": bool(row["is_admin"])}


def create_user(email: str, password: str, is_admin: bool = False) -> dict:
    """Create an account; raises AccountError if the email is taken or input is invalid."""
    email = _clean_email(email)
    _check_password(password)
    salt = secrets.token_hex(16)
    try:
        with connect() as db:
            row = db.execute(
                "INSERT INTO users (email, password_hash, salt, is_admin, created_at) VALUES (?, ?, ?, ?, ?)"
                " RETURNING *",
                (email, hash_password(password, salt), salt, int(is_admin), _now().isoformat()),
            ).fetchone()
    except INTEGRITY_ERRORS as exc:
        raise AccountError("An account with this email already exists.", 409) from exc
    return public_user(row)


def set_admin(email: str, password: str) -> dict:
    """Create the admin account, or reset an existing account's password and make it admin."""
    email = _clean_email(email)
    _check_password(password)
    salt = secrets.token_hex(16)
    with connect() as db:
        existing = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            db.execute(
                "UPDATE users SET password_hash = ?, salt = ?, is_admin = 1 WHERE id = ?",
                (hash_password(password, salt), salt, existing["id"]),
            )
            db.execute("DELETE FROM sessions WHERE user_id = ?", (existing["id"],))
            row = db.execute("SELECT * FROM users WHERE id = ?", (existing["id"],)).fetchone()
            return public_user(row)
    return create_user(email, password, is_admin=True)


HOSTED_MIN_ADMIN_PASSWORD = 14
_COMMON_WORDS = ("password", "admin", "satquery", "qwerty", "letmein", "welcome", "123456", "abcdef")


def hosted_admin_password_problem(password: str, email: str = "") -> str:
    """Why this admin password is too weak for an online deploy ("" when it is fine)."""
    if len(password) < HOSTED_MIN_ADMIN_PASSWORD:
        return f"use at least {HOSTED_MIN_ADMIN_PASSWORD} characters"
    if len(set(password)) < 8:
        return "use more different characters"
    classes = sum(
        bool(re.search(pattern, password)) for pattern in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]")
    )
    if classes < 3:
        return "mix at least three of: lower-case, upper-case, digits, symbols"
    lowered = password.lower()
    local = email.split("@")[0].lower()
    if any(word in lowered for word in _COMMON_WORDS) or (len(local) >= 4 and local in lowered):
        return "do not use common words or your email name"
    return ""


def seed_admin_from_env() -> None:
    """First-run seed: create the admin from SATQUERY_ADMIN_EMAIL/PASSWORD if none exists.

    Online (DATABASE_URL set or inside a Hugging Face Space) a weak password is
    refused: no admin is created and the reason is printed to the log.
    """
    settings = get_settings()
    if settings.satquery_demo or not settings.satquery_admin_email or not settings.satquery_admin_password:
        return
    password = settings.satquery_admin_password.get_secret_value()
    if settings.hosted:
        problem = hosted_admin_password_problem(password, settings.satquery_admin_email)
        if problem:
            print(
                f"Admin NOT created: SATQUERY_ADMIN_PASSWORD is too weak for an online site ({problem}).",
                file=sys.stderr,
            )
            return
    try:
        with connect() as db:
            if db.execute("SELECT 1 FROM users WHERE is_admin = 1").fetchone():
                return
        set_admin(settings.satquery_admin_email, password)
    except AccountError as exc:
        print(f"Admin NOT created: {exc}", file=sys.stderr)
    except Exception as exc:  # e.g. the database is unreachable; the app still starts
        print(f"Admin NOT created: database error ({type(exc).__name__}).", file=sys.stderr)


def _recent_failures(key: tuple[str, str], now: float) -> deque[float]:
    bucket = _failures[key]
    while bucket and bucket[0] < now - LOGIN_WINDOW_SECONDS:
        bucket.popleft()
    return bucket


def login_allowed(client: str, email: str) -> bool:
    """False when this client or this email has too many recent failed sign-ins."""
    now = time.monotonic()
    email = email.strip().lower()
    return (
        len(_recent_failures((client, email), now)) < LOGIN_MAX_FAILURES_PER_EMAIL
        and len(_recent_failures((client, "*"), now)) < LOGIN_MAX_FAILURES_PER_CLIENT
    )


def authenticate(email: str, password: str, client: str = "") -> dict:
    """Return the user for a correct email/password, else raise AccountError."""
    if not login_allowed(client, email):
        raise AccountError("Too many sign-in attempts. Wait 15 minutes and try again.", 429)
    clean = email.strip().lower()
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE email = ?", (clean,)).fetchone()
    # Hash even for unknown emails so timing does not reveal which accounts exist.
    salt = row["salt"] if row else "00" * 16
    actual = hash_password(password[:MAX_PASSWORD], salt)
    if not row or not hmac.compare_digest(actual, row["password_hash"]):
        now = time.monotonic()
        _recent_failures((client, clean), now).append(now)
        _recent_failures((client, "*"), now).append(now)
        raise AccountError("Email or password is incorrect.", 401)
    _failures.pop((client, clean), None)
    return public_user(row)


def create_session(user_id: int, remember: bool = True) -> tuple[str, str]:
    """Start a session; returns (cookie token, CSRF token)."""
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    expires = _now() + (timedelta(days=SESSION_DAYS) if remember else timedelta(hours=SHORT_SESSION_HOURS))
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE expires_at < ?", (_now().isoformat(),))
        db.execute(
            "INSERT INTO sessions (token_hash, user_id, csrf_token, expires_at) VALUES (?, ?, ?, ?)",
            (_token_hash(token), user_id, csrf, expires.isoformat()),
        )
    return token, csrf


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def session_user(token: str | None) -> tuple[dict, str] | None:
    """Return (user, csrf token) for a valid session cookie, else None."""
    if not token or len(token) > 200:
        return None
    with connect() as db:
        row = db.execute(
            """SELECT users.*, sessions.csrf_token, sessions.expires_at FROM sessions
               JOIN users ON users.id = sessions.user_id WHERE sessions.token_hash = ?""",
            (_token_hash(token),),
        ).fetchone()
    if not row or row["expires_at"] < _now().isoformat():
        return None
    return public_user(row), row["csrf_token"]


def end_session(token: str | None) -> None:
    """Sign out: forget the session."""
    if token:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


# ---- Reports -------------------------------------------------------------

DATA_URL = re.compile(r"data:(image/(?:png|jpeg));base64,([A-Za-z0-9+/=\s]+)\Z")
MAX_IMAGE_BYTES = 24 * 1024 * 1024  # a Full HD 1920x1920 PNG is about 10-12 MB

# Every picture the app saves is 1920 x 1920; a small file can still claim a huge size and fill the memory when
# it is unpacked, so the size written in the file is checked before anything is unpacked.
MAX_IMAGE_SIDE = 4000
MAX_IMAGE_PIXELS = 2000 * 4000
MAX_REPORT_PIXELS = 12 * 1920 * 1920 + 1_000_000  # twelve pictures, the most one save may hold


MAX_IMAGE_PARTS = 300  # parts before the picture data; real pictures have a handful


def _png_size(data: bytes) -> tuple[int, int]:
    """Width and height of a PNG, reading only the short labels of its parts up to the picture data."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[8:16] != b"\x00\x00\x00\rIHDR":
        raise ValueError("no PNG header")
    size = struct.unpack(">II", data[16:24])
    at = 33
    for _ in range(MAX_IMAGE_PARTS):
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        if kind == b"IDAT":
            return size
        if kind == b"IHDR":  # a second header could claim another size
            raise ValueError("two PNG headers")
        at += length + 12
    raise ValueError("too many PNG parts")


# The only parts a normal photo or saved map has before its picture data: sizes (baseline, extended, progressive),
# tables, restart interval, app notes and comments. Any other label is refused, so this check and the library
# that later opens the picture can never disagree about where a part ends.
_JPEG_SIZES = {0xC0, 0xC1, 0xC2}
_JPEG_PARTS = {*_JPEG_SIZES, 0xC4, 0xDB, 0xDD, 0xFE, *range(0xE0, 0xF0)}


def _jpeg_size(data: bytes) -> tuple[int, int]:
    """Width and height of a JPEG, reading only the labels of its parts up to the picture data."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("no JPEG header")
    size, at = None, 2
    for _ in range(MAX_IMAGE_PARTS):
        start, kind, length = struct.unpack(">BBH", data[at : at + 4])
        if start != 0xFF or length < 2:
            raise ValueError("broken JPEG part")
        if kind == 0xDA and size:
            return size
        if kind not in _JPEG_PARTS:
            raise ValueError("unknown JPEG part")
        if kind in _JPEG_SIZES:
            if size:  # a second header could claim another size
                raise ValueError("two JPEG headers")
            height, width = struct.unpack(">HH", data[at + 5 : at + 9])
            size = (width, height)
        at += length + 2
    raise ValueError("too many JPEG parts")


def image_pixels(raw: bytes) -> int:
    """Pixels of a PNG or JPEG, from its header only; raises AccountError when it is too large to open safely."""
    from PIL import Image

    data = memoryview(raw)
    try:
        width, height = _png_size(data) if data[:1] == b"\x89" else _jpeg_size(data)
        if not width or not height:
            raise ValueError("empty picture")
        # Few parts by now, so the library reads the header quickly; both must see the same picture.
        with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as picture:
            if picture.size != (width, height) or picture.format not in ("PNG", "JPEG"):
                raise ValueError("unclear picture size")
    except Image.DecompressionBombError as exc:
        raise AccountError("A report picture is too large.", 422) from exc
    except Exception as exc:  # noqa: BLE001 - any broken file is the sender's problem, not a crash
        raise AccountError("A report image could not be read.", 422) from exc
    if max(width, height) > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
        raise AccountError("A report picture is too large.", 422)
    return width * height


def check_report_pixels(pictures) -> None:
    """All pictures of one report together (each is checked on its own first)."""
    total = 0
    for data in pictures:
        total += image_pixels(data)
        if total > MAX_REPORT_PIXELS:
            raise AccountError("The pictures in this report are too large together.", 422)


def decode_image(data_url: str) -> tuple[str, bytes]:
    """Decode a PNG/JPEG data URL; raises AccountError for anything else."""
    match = DATA_URL.match(data_url)
    if not match:
        raise AccountError("Report images must be PNG or JPEG pictures.", 422)
    try:
        data = base64.b64decode(match.group(2), validate=False)
    except (binascii.Error, ValueError) as exc:
        raise AccountError("A report image could not be read.", 422) from exc
    signature = b"\x89PNG\r\n\x1a\n" if match.group(1) == "image/png" else b"\xff\xd8\xff"
    if not data.startswith(signature) or len(data) > MAX_IMAGE_BYTES:
        raise AccountError("A report image is not a valid picture or is too large.", 422)
    image_pixels(data)
    return match.group(1), data


def _lock_report(db, user_id: int, report_id: str) -> None:
    """Saves of one report go one after the other until commit, so two at once cannot pass the size limit together."""
    if using_postgres():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(?, 0))", (f"report:{user_id}:{report_id}",))
    else:
        db.execute("BEGIN IMMEDIATE")


def _check_stored_pictures(db, user_id: int, report_id: str, images: list[tuple[str, str, bytes]]) -> None:
    """A later save adds to the pictures already kept, so the whole report is counted, not only this save."""
    from . import light_server

    new = {name for name, _, _ in images}
    kept = [
        row
        for row in db.execute(
            "SELECT name, LENGTH(data) AS size FROM report_images WHERE user_id = ? AND report_id = ?",
            (user_id, report_id),
        ).fetchall()
        if row["name"] not in new
    ]
    size = sum(row["size"] for row in kept) + sum(len(data) for _, _, data in images)
    if light_server.on() and size > light_server.MAX_REPORT:
        raise AccountError("The pictures in this report are too large together.", 422)

    def pictures():
        yield from (data for _, _, data in images)
        for row in kept:  # one at a time, not all in memory
            yield db.execute(
                "SELECT data FROM report_images WHERE user_id = ? AND report_id = ? AND name = ?",
                (user_id, report_id, row["name"]),
            ).fetchone()["data"]

    check_report_pixels(pictures())


def save_report(user_id: int, report_id: str, report: dict) -> dict:
    """Create or replace one of this user's reports (images stored separately)."""
    images = [(name, *decode_image(url)) for name, url in report.pop("images", {}).items()]
    now = _now().isoformat()
    body = json.dumps(report, separators=(",", ":"))
    with connect() as db:
        _lock_report(db, user_id, report_id)
        if images:
            _check_stored_pictures(db, user_id, report_id, images)
        existing = db.execute(
            "SELECT created_at FROM reports WHERE user_id = ? AND id = ?", (user_id, report_id)
        ).fetchone()
        created = existing["created_at"] if existing else now
        # Upsert: a later save never drops pictures an earlier save already stored
        # (saves can arrive out of order while late images load).
        db.execute(
            """INSERT INTO reports (id, user_id, created_at, updated_at, module, question, area, answer, body)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (user_id, id) DO UPDATE SET updated_at = excluded.updated_at,
               module = excluded.module, question = excluded.question, area = excluded.area,
               answer = excluded.answer, body = excluded.body""",
            (
                report_id,
                user_id,
                created,
                now,
                report["module"],
                report["question"],
                report["area"],
                report["answer"],
                body,
            ),
        )
        start = db.execute(
            "SELECT COALESCE(MAX(position) + 1, 0) FROM report_images WHERE user_id = ? AND report_id = ?",
            (user_id, report_id),
        ).fetchone()[0]
        db.executemany(
            """INSERT INTO report_images (user_id, report_id, name, position, mime, data) VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (user_id, report_id, name) DO UPDATE SET mime = excluded.mime, data = excluded.data""",
            [
                (user_id, report_id, name, start + i, mime, data)
                for i, (name, mime, data) in enumerate(images)
            ],
        )
    return {"id": report_id, "created_at": created}


def _summary(row, image_names: list[str]) -> dict:
    body = json.loads(row["body"])
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "module": row["module"],
        "question": row["question"],
        "area": row["area"],
        "answer": row["answer"],
        "images": image_names,
        "charts": body.get("charts", []),
    }


def list_reports(user_id: int) -> list[dict]:
    """This user's reports, newest first (no image bytes)."""
    with connect() as db:
        rows = db.execute(
            "SELECT * FROM reports WHERE user_id = ? ORDER BY created_at DESC", (user_id,)
        ).fetchall()
        names: dict[str, list[str]] = defaultdict(list)
        for image in db.execute(
            "SELECT report_id, name FROM report_images WHERE user_id = ? ORDER BY position", (user_id,)
        ):
            names[image["report_id"]].append(image["name"])
    return [_summary(row, names[row["id"]]) for row in rows]


def get_report(user_id: int, report_id: str, with_images: bool = True) -> dict | None:
    """One of this user's reports with its saved data (and images as data URLs)."""
    from . import light_server

    with connect() as db:
        row = db.execute(
            "SELECT * FROM reports WHERE user_id = ? AND id = ?", (user_id, report_id)
        ).fetchone()
        if not row:
            return None
        size = db.execute(
            "SELECT COALESCE(SUM(LENGTH(data)), 0) FROM report_images WHERE user_id = ? AND report_id = ?",
            (user_id, report_id),
        ).fetchone()[0]
        if light_server.on() and size > light_server.MAX_REPORT:  # saved earlier on the full version
            raise AccountError("The pictures in this report are too large to open on this server.", 422)
        images = db.execute(
            "SELECT name, mime, data FROM report_images WHERE user_id = ? AND report_id = ? ORDER BY position",
            (user_id, report_id),
        ).fetchall()
    report = {**json.loads(row["body"]), "id": row["id"], "created_at": row["created_at"]}
    report["images"] = (
        {img["name"]: f"data:{img['mime']};base64,{base64.b64encode(img['data']).decode()}" for img in images}
        if with_images
        else {}
    )
    report["_image_bytes"] = [(img["name"], img["mime"], img["data"]) for img in images]
    return report


def get_report_image(user_id: int, report_id: str, name: str) -> tuple[str, bytes] | None:
    """One saved image of one of this user's reports."""
    with connect() as db:
        row = db.execute(
            "SELECT mime, data FROM report_images WHERE user_id = ? AND report_id = ? AND name = ?",
            (user_id, report_id, name),
        ).fetchone()
    return (row["mime"], row["data"]) if row else None


def delete_report(user_id: int, report_id: str) -> bool:
    """Delete one of this user's reports; False if it is not theirs or does not exist."""
    with connect() as db:
        cursor = db.execute("DELETE FROM reports WHERE user_id = ? AND id = ?", (user_id, report_id))
    return cursor.rowcount > 0


# ---- Admin ---------------------------------------------------------------


def list_users() -> list[dict]:
    """All users with how many reports each has saved."""
    with connect() as db:
        rows = db.execute(
            """SELECT users.id, users.email, users.is_admin, users.created_at, COUNT(reports.id) AS reports
               FROM users LEFT JOIN reports ON reports.user_id = users.id
               GROUP BY users.id ORDER BY users.created_at"""
        ).fetchall()
    return [
        {
            "id": row["id"],
            "email": row["email"],
            "is_admin": bool(row["is_admin"]),
            "created_at": row["created_at"],
            "reports": row["reports"],
        }
        for row in rows
    ]


def delete_user(user_id: int) -> bool:
    """Delete a user with all their sessions and reports."""
    with connect() as db:
        cursor = db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    return cursor.rowcount > 0


def main(argv: list[str] | None = None) -> int:
    """Command line: create or reset the admin account."""
    parser = argparse.ArgumentParser(prog="python -m app.accounts")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="create the admin account or reset its password")
    admin.add_argument("--email", required=True)
    args = parser.parse_args(argv)
    password = os.environ.get("SATQUERY_ADMIN_PASSWORD") or getpass.getpass("Admin password: ")
    if get_settings().hosted:
        problem = hosted_admin_password_problem(password, args.email)
        if problem:
            print(f"Password too weak for an online site: {problem}.", file=sys.stderr)
            return 1
    try:
        user = set_admin(args.email, password)
    except AccountError as exc:
        print(exc, file=sys.stderr)
        return 1
    where = "PostgreSQL (DATABASE_URL)" if using_postgres() else db_path()
    print(f"Admin account ready: {user['email']} (database: {where})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
