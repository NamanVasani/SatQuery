"""Hosted deploys: Postgres storage, SQLite -> Postgres copy, strong admin password, Secure cookies.

The Postgres tests need SATQUERY_TEST_POSTGRES_URL (CI provides one) and are
skipped otherwise; tests/test_accounts.py also runs against Postgres then.
"""
import base64
import os
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import accounts, main
POSTGRES_URL = os.environ.get("SATQUERY_TEST_POSTGRES_URL", "")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8z8DAwMDAxMDAwMDAAAANHQEDasKb6QAAAABJRU5ErkJggg=="
)
PNG = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
STRONG = "Kite-Sunrise-42-Mango"
needs_postgres = pytest.mark.skipif(not POSTGRES_URL, reason="SATQUERY_TEST_POSTGRES_URL not set")


def _report():
    return {
        "module": "Optical Analysis",
        "question": "How green?",
        "area": "Ahmedabad",
        "answer": "12%",
        "images": {"Natural colour": PNG},
    }


@pytest.mark.parametrize(
    "password, ok",
    [
        ("short1A!", False),
        ("aaaaaaaaaaaaaaaaaa", False),
        ("alllowercaseletters", False),
        ("MyPassword-12345", False),
        ("Admin-Zebra-2026x", False),
        (STRONG, True),
    ],
)
def test_hosted_admin_password_rules(password, ok):
    assert (accounts.hosted_admin_password_problem(password, "naman@example.com") == "") is ok


def test_weak_admin_password_is_refused_online(monkeypatch, capsys):
    monkeypatch.setenv("SPACE_ID", "someone/SatQuery-AI")
    monkeypatch.setattr(main.settings, "satquery_admin_email", "admin@example.com")
    monkeypatch.setattr(main.settings, "satquery_admin_password", SecretStr("seeded password"))
    accounts.seed_admin_from_env()
    assert "too weak" in capsys.readouterr().err
    assert accounts.list_users() == []
    monkeypatch.setattr(main.settings, "satquery_admin_password", SecretStr(STRONG))
    accounts.seed_admin_from_env()
    assert accounts.authenticate("admin@example.com", STRONG)["is_admin"] is True


def test_weak_admin_password_still_allowed_on_localhost(monkeypatch):
    monkeypatch.delenv("SPACE_ID", raising=False)
    monkeypatch.setattr(main.settings, "satquery_admin_email", "admin@example.com")
    monkeypatch.setattr(main.settings, "satquery_admin_password", SecretStr("seeded password"))
    if POSTGRES_URL:
        pytest.skip("with DATABASE_URL set the app counts as hosted")
    accounts.seed_admin_from_env()
    assert accounts.authenticate("admin@example.com", "seeded password")["is_admin"] is True


def test_cli_refuses_weak_admin_password_online(monkeypatch):
    monkeypatch.setenv("SPACE_ID", "someone/SatQuery-AI")
    monkeypatch.setenv("SATQUERY_ADMIN_PASSWORD", "admin password 1")
    assert accounts.main(["create-admin", "--email", "admin@example.com"]) == 1


def test_session_cookie_is_secure_online(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)
    client = TestClient(main.app, base_url="https://testserver", headers={"Origin": "http://127.0.0.1:3000"})
    body = {"email": "a@example.com", "password": "correct horse 1"}
    if not POSTGRES_URL:
        local = client.post("/api/auth/signup", json=body).headers["set-cookie"].lower()
        assert "secure" not in local
        body = {"email": "b@example.com", "password": "correct horse 1"}
    monkeypatch.setenv("SPACE_ID", "someone/SatQuery-AI")
    online = client.post("/api/auth/signup", json=body).headers["set-cookie"].lower()
    assert "secure" in online and "httponly" in online


def test_sqlite_stays_default_without_database_url(tmp_path):
    if POSTGRES_URL:
        pytest.skip("running the Postgres variant")
    assert not accounts.using_postgres()
    accounts.create_user("local@example.com", "a long password")
    assert Path(main.settings.satquery_db_path).is_file()


@needs_postgres
def test_postgres_stores_users_reports_and_images():
    assert accounts.using_postgres()
    user = accounts.create_user("pg@example.com", "a long password")
    with pytest.raises(accounts.AccountError):
        accounts.create_user("PG@example.com", "a long password")
    accounts.save_report(user["id"], "r1", _report())
    assert accounts.get_report_image(user["id"], "r1", "Natural colour") == ("image/png", PNG_BYTES)
    assert accounts.list_reports(user["id"])[0]["images"] == ["Natural colour"]
    assert accounts.delete_report(user["id"], "r1") is True
    assert accounts.delete_report(user["id"], "r1") is False


@needs_postgres
def test_sqlite_data_is_copied_to_postgres(tmp_path, monkeypatch):
    import migrate_sqlite_to_postgres as migrate

    # Build a SQLite file with the real app code, then point the app at Postgres.
    source = tmp_path / "old.sqlite3"
    monkeypatch.setattr(main.settings, "database_url", None)
    monkeypatch.setattr(main.settings, "satquery_db_path", str(source))
    old = accounts.create_user("old@example.com", "old password 1")
    accounts.save_report(old["id"], "keep1", _report())
    monkeypatch.setattr(main.settings, "database_url", SecretStr(POSTGRES_URL))

    assert migrate.migrate(source) == {"users": 1, "reports": 1, "report_images": 1}
    assert migrate.migrate(source)["users"] == 1  # second run skips existing rows
    assert accounts.authenticate("old@example.com", "old password 1")["id"] == old["id"]
    assert accounts.get_report_image(old["id"], "keep1", "Natural colour") == ("image/png", PNG_BYTES)
    new = accounts.create_user("new@example.com", "new password 1")
    assert new["id"] > old["id"]
    with sqlite3.connect(source) as db:  # the SQLite file is untouched
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_login_limit_uses_visitor_address_online(monkeypatch):
    from starlette.requests import Request

    from app.account_routes import _client_address

    def request(host, forwarded):
        headers = [(b"x-satquery-client", forwarded.encode())] if forwarded else []
        return Request({"type": "http", "client": (host, 1), "headers": headers})

    assert _client_address(request("127.0.0.1", "1.2.3.4")) == ("127.0.0.1" if not POSTGRES_URL else "1.2.3.4")
    monkeypatch.setenv("SPACE_ID", "someone/SatQuery-AI")
    assert _client_address(request("127.0.0.1", "9.9.9.9, 1.2.3.4")) == "1.2.3.4"
    assert _client_address(request("8.8.8.8", "1.2.3.4")) == "8.8.8.8"
