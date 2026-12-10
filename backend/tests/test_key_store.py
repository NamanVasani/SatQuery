"""Copernicus key resilience: admin-only key update, encrypted storage, expiry reminder, health record."""
from datetime import date, timedelta

import pytest
from fastapi import HTTPException

from app import accounts, key_store, main
from tests.test_accounts import browser

SECRET = "super-secret-value-123"


class FakeCDSE:
    def __init__(self, good=True):
        self.good = good
        self.forgot = False

    def credentials(self):
        return key_store.stored_credentials() or ("env-id-abcd", "env-secret")

    def forget_token(self):
        self.forgot = True

    async def fetch_token(self, http, client_id, client_secret):
        if not self.good or client_secret != SECRET:
            raise HTTPException(502, main.cdse_messages.AUTH_REJECTED)
        return "token", 600

    async def token(self, http):
        return "token"


@pytest.fixture
def admin(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)
    accounts.create_user("boss@example.com", "correct horse 1", is_admin=True)
    accounts.create_user("user@example.com", "correct horse 1")
    fake = FakeCDSE()
    main.app.dependency_overrides[main.service] = lambda: fake
    yield fake
    main.app.dependency_overrides.pop(main.service, None)


def login(email):
    client = browser()
    response = client.post("/api/auth/login", json={"email": email, "password": "correct horse 1"})
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return client


def test_only_admin_can_see_or_change_the_key(admin):
    user = login("user@example.com")
    assert user.get("/api/admin/satellite-key").status_code == 403
    assert user.put("/api/admin/satellite-key", json={"client_id": "abc-1234", "client_secret": SECRET}).status_code == 403


def test_good_key_is_tested_saved_encrypted_and_never_returned(admin):
    boss = login("boss@example.com")
    response = boss.put(
        "/api/admin/satellite-key",
        json={"client_id": "new-client-9876", "client_secret": SECRET, "expires_on": str(date.today() + timedelta(days=60))},
    )
    assert response.status_code == 200, response.text
    assert SECRET not in response.text and "new-client-9876" not in response.text
    body = response.json()
    assert body["client_id_hint"] == "…9876" and body["source"] == "admin" and admin.forgot
    with accounts.connect() as db:
        raw = db.execute("SELECT value FROM app_settings WHERE name = 'copernicus_key'").fetchone()["value"]
    assert SECRET not in raw and "new-client" not in raw  # encrypted at rest
    key_store.clear_cache()
    assert key_store.stored_credentials() == ("new-client-9876", SECRET)


def test_rejected_key_is_not_saved(admin):
    boss = login("boss@example.com")
    response = boss.put("/api/admin/satellite-key", json={"client_id": "bad-client", "client_secret": "wrong-secret"})
    assert response.status_code == 400 and "was not saved" in response.json()["detail"]
    assert key_store.stored_credentials() is None


def test_key_update_needs_csrf(admin):
    boss = login("boss@example.com")
    del boss.headers["X-CSRF-Token"]
    assert boss.put("/api/admin/satellite-key", json={"client_id": "abc-1234", "client_secret": SECRET}).status_code == 403


def test_updates_off_on_hosted_without_secret_key(admin, monkeypatch):
    monkeypatch.delenv("SATQUERY_SECRET_KEY")
    monkeypatch.setenv("SPACE_ID", "x/y")
    boss = login("boss@example.com")
    assert boss.get("/api/admin/satellite-key").json()["updates_enabled"] is False
    assert boss.put("/api/admin/satellite-key", json={"client_id": "abc-1234", "client_secret": SECRET}).status_code == 409


def test_expiry_reminder_14_days_before_and_after_expiry():
    today = date(2026, 12, 1)
    assert key_store.expiry_warning({"expires_on": "2027-01-01"}, today) == (31, None)
    days, text = key_store.expiry_warning({"expires_on": "2026-12-11"}, today)
    assert days == 10 and "expires in 10 days" in text
    days, text = key_store.expiry_warning({"expires_on": "2026-11-30"}, today)
    assert days == -1 and "expired" in text


def test_status_shows_reminder_and_last_success(admin):
    boss = login("boss@example.com")
    boss.put("/api/admin/satellite-key/expiry", json={"expires_on": str(date.today() + timedelta(days=5))})
    key_store.record(True)
    status = boss.get("/api/satellite/status").json()
    assert status["ok"] and "expires in 5 days" in status["warning"] and status["last_success"]


def test_rejected_key_keeps_reports_message(admin):
    async def broken(http):
        raise HTTPException(502, main.cdse_messages.AUTH_REJECTED)
    admin.token = broken
    status = login("boss@example.com").get("/api/satellite/status").json()
    assert status["ok"] is False and status["state"] == "rejected" and "Saved reports stay available" in status["message"]


def test_client_prefers_admin_saved_key_over_env():
    from app.cdse import CDSEClient
    from app.config import Settings
    client = CDSEClient(Settings(_env_file=None, cdse_client_id="env-id", cdse_client_secret="env-secret"))
    assert client.credentials() == ("env-id", "env-secret")
    key_store.save_credentials("admin-id", SECRET, None)
    assert client.credentials() == ("admin-id", SECRET)
