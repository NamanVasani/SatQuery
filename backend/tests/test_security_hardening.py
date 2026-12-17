"""Security pass: job ownership, admin audit log, optional CAPTCHA, credential repr."""
import logging
import time

import httpx
import pytest
from pydantic import SecretStr

from app import accounts, captcha, city_report, main
from app.account_routes import Credentials

from tests.test_accounts import browser, signed_in


@pytest.fixture
def auth_on(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)


def _signup(client, email):
    response = client.post("/api/auth/signup", json={"email": email, "password": "correct horse 1"})
    assert response.status_code == 200, response.text
    client.headers[accounts.CSRF_HEADER] = response.json()["csrf_token"]
    return response.json()["user"]


def test_city_report_job_is_visible_to_its_owner_only(auth_on):
    owner, other = browser(), browser()
    owner_id = _signup(owner, "owner@example.com")["id"]
    _signup(other, "other@example.com")
    city_report._JOBS["job-owner-test"] = {
        "status": "running", "done": [], "timings": {}, "started": time.time(), "owner": f"user:{owner_id}",
    }
    try:
        assert owner.get("/api/cityreport/job/job-owner-test").status_code == 200
        assert other.get("/api/cityreport/job/job-owner-test").status_code == 404
    finally:
        city_report._JOBS.pop("job-owner-test", None)


def test_admin_actions_and_refusals_are_audited(auth_on, monkeypatch, caplog):
    monkeypatch.setenv("SATQUERY_ADMIN_PASSWORD", "Owl-Kite-Sunrise-42")
    assert accounts.main(["create-admin", "--email", "admin@satquery.local"]) == 0
    user = signed_in("victim@example.com")
    victim_id = user.get("/api/auth/me").json()["user"]["id"]
    caplog.set_level(logging.WARNING, logger="satquery.audit")
    assert user.get("/api/admin/users").status_code == 403
    assert any("action=refused" in r.message and "victim@example.com" in r.message for r in caplog.records)
    admin = browser()
    login = admin.post("/api/auth/login", json={"email": "admin@satquery.local", "password": "Owl-Kite-Sunrise-42"})
    admin.headers[accounts.CSRF_HEADER] = login.json()["csrf_token"]
    assert admin.delete(f"/api/admin/users/{victim_id}").status_code == 200
    line = next(r.message for r in caplog.records if "action=delete-user" in r.message)
    assert f"target_user={victim_id}" in line and "admin@satquery.local" in line
    assert "Owl-Kite" not in " ".join(r.message for r in caplog.records)


def test_captcha_is_off_by_default(auth_on):
    client = browser()
    assert client.get("/api/auth/captcha").json() == {"site_key": None}
    assert client.post("/api/auth/signup", json={"email": "a@example.com", "password": "correct horse 1"}).status_code == 200


def test_captcha_when_on_refuses_missing_or_bad_tokens(auth_on, monkeypatch):
    monkeypatch.setattr(main.settings, "turnstile_site_key", "site-key")
    monkeypatch.setattr(main.settings, "turnstile_secret_key", SecretStr("secret-key"))
    sent = {}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, data):
            sent.update(data)
            return httpx.Response(200, json={"success": data["response"] == "good-token"})

    monkeypatch.setattr(captcha.httpx, "AsyncClient", FakeClient)
    client = browser()
    assert client.get("/api/auth/captcha").json() == {"site_key": "site-key"}
    body = {"email": "b@example.com", "password": "correct horse 1"}
    assert client.post("/api/auth/signup", json=body).status_code == 400
    assert client.post("/api/auth/signup", json={**body, "captcha": "bad"}).status_code == 400
    assert client.post("/api/auth/signup", json={**body, "captcha": "good-token"}).status_code == 200
    assert sent["secret"] == "secret-key"
    assert client.post("/api/auth/login", json={**body, "captcha": "bad"}).status_code == 400
    assert client.post("/api/auth/login", json={**body, "captcha": "good-token"}).status_code == 200


def test_credentials_never_show_the_password():
    text = repr(Credentials(email="x@example.com", password="hunter22-secret"))
    assert "hunter22" not in text and "hunter22" not in str(Credentials(email="x@example.com", password="hunter22-secret"))


def test_hosted_sign_in_limit_counts_each_visitor_separately(auth_on, monkeypatch):
    """Behind nginx every request comes from loopback; one visitor must not lock out the others."""
    from fastapi.testclient import TestClient

    monkeypatch.setenv("SPACE_ID", "test-space")  # makes the app count as hosted
    client = TestClient(main.app, base_url="https://testserver", client=("127.0.0.1", 50000))
    body = {"email": "nobody@example.com", "password": "wrong password"}
    for _ in range(40):
        client.post("/api/auth/login", json=body, headers={"X-SatQuery-Client": "203.0.113.9"})
    blocked = client.post("/api/auth/login", json=body, headers={"X-SatQuery-Client": "203.0.113.9"})
    other = client.post("/api/auth/login", json=body, headers={"X-SatQuery-Client": "198.51.100.7"})
    assert blocked.status_code == 429
    assert other.status_code != 429
