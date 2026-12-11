"""Create the tables of newer features in the same database as accounts (SQLite or Postgres)."""

from __future__ import annotations

import threading

from . import accounts

_ready: set[str] = set()
_lock = threading.Lock()


def ensure_tables(name: str, statements: list[str]) -> None:
    """Run CREATE TABLE IF NOT EXISTS statements once per database (portable SQL only)."""
    key = f"{name}:{accounts.database_url() or accounts.db_path().resolve()}"
    if key in _ready:
        return
    with _lock:
        if key in _ready:
            return
        with accounts.connect() as db:
            for statement in statements:
                db.execute(statement)
        _ready.add(key)
