"""Copy users and saved reports from the local SQLite file into PostgreSQL (optional).

Run from the backend folder with the target URL in DATABASE_URL (never on the
command line, so it does not end up in your shell history):

    read -rs DATABASE_URL && export DATABASE_URL     # paste the URL, press Enter
    python scripts/migrate_sqlite_to_postgres.py               # default SQLite file
    python scripts/migrate_sqlite_to_postgres.py --sqlite data/satquery.sqlite3

Safe to run twice: rows that already exist in Postgres are skipped. Sessions
are not copied, so everyone signs in again online. The SQLite file is only
read, never changed.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import accounts  # noqa: E402

TABLES = {
    "users": ["id", "email", "password_hash", "salt", "is_admin", "created_at"],
    "reports": ["id", "user_id", "created_at", "updated_at", "module", "question", "area", "answer", "body"],
    "report_images": ["user_id", "report_id", "name", "position", "mime", "data"],
}


def migrate(sqlite_file: Path) -> dict[str, int]:
    """Copy every table; returns how many rows each table had in SQLite."""
    if not accounts.using_postgres():
        raise SystemExit("Set DATABASE_URL to the Postgres URL first.")
    if not sqlite_file.is_file():
        raise SystemExit(f"No SQLite file at {sqlite_file}")
    source = sqlite3.connect(f"{sqlite_file.resolve().as_uri()}?mode=ro", uri=True)
    counts = {}
    try:
        with accounts.connect() as db:
            for table, columns in TABLES.items():
                rows = source.execute(f"SELECT {', '.join(columns)} FROM {table}").fetchall()
                counts[table] = len(rows)
                db.executemany(
                    f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})"
                    " ON CONFLICT DO NOTHING",
                    rows,
                )
            # New sign-ups must get ids after the copied ones.
            db.execute(
                "SELECT setval(pg_get_serial_sequence('users', 'id'), GREATEST((SELECT MAX(id) FROM users), 1))"
            )
    finally:
        source.close()
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sqlite", type=Path, default=accounts.db_path(), help="SQLite file to read")
    args = parser.parse_args(argv)
    counts = migrate(args.sqlite)
    print("Copied (rows already present were skipped): " + ", ".join(f"{t} {n}" for t, n in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
