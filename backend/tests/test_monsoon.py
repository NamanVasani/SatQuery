"""Monsoon tracker: season gate, weekly budget, quota stop, storage and the public map data."""

import asyncio
from datetime import date

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import accounts, main, monsoon, providers, quota_guard

JULY = date(2026, 7, 15)
N = len(monsoon.load_districts()["districts"])


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    quota_guard.reset()
    monkeypatch.setattr(main.settings, "satellite_quota_blocked_until", "")
    monkeypatch.setattr(main.settings, "monsoon_months", "6,7,8,9")
    monkeypatch.setattr(main.settings, "monsoon_max_checks_per_week", 16)
    monkeypatch.setattr(main.settings, "monsoon_scheduler", True)
    monkeypatch.setattr(main.settings, "satquery_sample_checks", False)
    from pydantic import SecretStr

    monkeypatch.setattr(main.settings, "cdse_client_id", "test-id")  # fake key: CI has no .env
    monkeypatch.setattr(main.settings, "cdse_client_secret", SecretStr("test-secret"))
    yield
    quota_guard.reset()


def counter(value=1.5):
    calls = []

    async def check(bbox):
        calls.append(bbox)
        return {"flooded_km2": value, "flooded_share": 0.01, "analysed_km2": 1800.0, "latest_date": "2026-07-14"}

    return check, calls


def test_districts_table_is_small_boxes_inside_india_with_source():
    data = monsoon.load_districts()
    assert "not official" in data["source"].casefold()
    for d in data["districts"]:
        w, s, e, n = d["bbox"]
        assert e - w <= 0.5 and n - s <= 0.5  # flood_check.MAX_AREA_DEGREES
        assert 68 < w < e < 98 and 6 < s < n < 36


def test_run_stores_results_and_week_change():
    check, calls = counter(2.0)
    run = asyncio.run(monsoon.run_monsoon("admin", checker=check, today=JULY))
    assert run["status"] == "done" and len(calls) == N
    check2, _ = counter(5.0)
    asyncio.run(monsoon.run_monsoon("admin", checker=check2, today=date(2026, 7, 22)))
    view = monsoon.latest_view(today=date(2026, 7, 23))
    props = view["features"][0]["properties"]
    assert props["flooded_km2"] == 5.0 and props["change_km2"] == 3.0 and props["previous_week"] == "2026-W29"
    assert view["state"] == "active" and view["last_updated"]


def test_weekly_budget_is_strict(monkeypatch):
    monkeypatch.setattr(main.settings, "monsoon_max_checks_per_week", 3)
    check, calls = counter()
    run = asyncio.run(monsoon.run_monsoon("admin", checker=check, today=JULY))
    assert len(calls) == 3 and run["status"] == "partial"
    again = asyncio.run(monsoon.run_monsoon("admin", checker=check, today=JULY))
    assert again["status"] == "skipped_budget" and len(calls) == 3


def test_known_quota_block_and_missing_key_and_missing_logic(monkeypatch):
    check, calls = counter()
    # Copernicus only (admin forced it): a known quota block and a missing key stop the run.
    monkeypatch.setattr(providers, "backup_available", lambda: False)
    monkeypatch.setattr(main.settings, "satellite_quota_blocked_until", "2027-01-01")
    assert asyncio.run(monsoon.run_monsoon("admin", checker=check, today=JULY))["status"] == "skipped_quota"
    monkeypatch.setattr(main.settings, "satellite_quota_blocked_until", "")
    monkeypatch.setattr(main.settings, "cdse_client_id", "")
    assert asyncio.run(monsoon.run_monsoon("admin", checker=check, today=JULY))["status"] == "skipped_no_key"
    monkeypatch.setattr(main.settings, "satquery_sample_checks", False)
    monkeypatch.setattr(monsoon, "flood_logic_checker", lambda: None)
    assert asyncio.run(monsoon.run_monsoon("admin", today=JULY))["status"] == "skipped_no_flood_logic"
    assert calls == []


def test_quota_block_does_not_stop_run_while_backup_provider_works(monkeypatch):
    """Deep QA P07: with Planetary Computer / Earth Search available, a Copernicus quota block is no reason to skip."""
    check, calls = counter()
    monkeypatch.setattr(providers, "backup_available", lambda: True)
    monkeypatch.setattr(main.settings, "satellite_quota_blocked_until", "2027-01-01")
    monkeypatch.setattr(main.settings, "cdse_client_id", "")
    run = asyncio.run(monsoon.run_monsoon("admin", checker=check, today=JULY))
    assert run["status"] not in {"skipped_quota", "skipped_no_key"} and calls
    assert monsoon.latest_view(JULY)["quota_blocked_until"] is None


def test_quota_refusal_mid_run_stops_and_keeps_done(monkeypatch):
    monkeypatch.setattr(main.settings, "cdse_client_id", "id")
    calls = []

    async def check(bbox):
        calls.append(bbox)
        if len(calls) == 4:
            raise HTTPException(503, "Copernicus refused processing (403)")
        return {"flooded_km2": 1.0, "flooded_share": 0.01, "analysed_km2": 10.0, "latest_date": "2026-07-14"}

    from pydantic import SecretStr

    monkeypatch.setattr(main.settings, "cdse_client_secret", SecretStr("s"))
    run = asyncio.run(monsoon.run_monsoon("admin", checker=check, today=JULY))
    assert run["status"] == "partial" and run["checks_used"] == 3 and len(calls) == 4
    assert quota_guard.blocked_until(JULY) == date(2026, 8, 1)
    assert sum(1 for f in monsoon.latest_view(JULY)["features"] if f["properties"]["flooded_km2"] is not None) == 3


def test_scheduler_only_in_season_once_per_week(monkeypatch):
    monkeypatch.setattr(main.settings, "satquery_sample_checks", True)
    assert asyncio.run(monsoon.scheduled_tick(today=date(2026, 12, 11))) is None
    first = asyncio.run(monsoon.scheduled_tick(today=JULY))
    assert first["status"] == "done" and first["sample"] is True
    assert asyncio.run(monsoon.scheduled_tick(today=JULY)) is None
    monkeypatch.setattr(main.settings, "monsoon_scheduler", False)
    assert asyncio.run(monsoon.scheduled_tick(today=date(2026, 8, 5))) is None


def test_public_endpoint_needs_no_sign_in_but_admin_run_does(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)
    client = TestClient(main.app)
    latest = client.get("/api/monsoon/latest")
    assert latest.status_code == 200
    body = latest.json()
    assert body["type"] == "FeatureCollection" and len(body["features"]) == N and body["caveats"]
    assert client.post("/api/admin/monsoon/run").status_code == 401
    accounts.create_user("person@example.com", "long-password-1")
    client.post("/api/auth/login", json={"email": "person@example.com", "password": "long-password-1"})
    csrf = client.get("/api/auth/me").json().get("csrf", "")
    refused = client.post("/api/admin/monsoon/run", headers={accounts.CSRF_HEADER: csrf})
    assert refused.status_code == 403


def test_slow_districts_show_a_plain_reason_and_mark_the_run_partial():
    """Retest bug: 10 of 16 districts timed out and the table only showed "–" with no reason."""
    calls = []

    async def check(bbox):
        calls.append(bbox)
        if len(calls) % 2 == 0:
            raise HTTPException(504, "The satellite server is slow right now")
        return {"flooded_km2": 1.0, "flooded_share": 0.01, "analysed_km2": 10.0, "latest_date": "2026-07-14"}

    run = asyncio.run(monsoon.run_monsoon("admin", checker=check, today=JULY))
    assert run["status"] == "partial" and "could not be checked" in run["note"]
    view = monsoon.latest_view(JULY)
    problems = [f["properties"]["problem"] for f in view["features"] if f["properties"]["flooded_km2"] is None]
    assert problems and all("satellite server is slow" in p and "next run" in p for p in problems)
    assert all(not f["properties"]["problem"] for f in view["features"] if f["properties"]["flooded_km2"] is not None)
    assert "could not be checked" in view["last_run"]["note"]


def test_timeout_note_is_plain_even_for_old_wording():
    from app import monsoon

    old = {"checked_at": "2026-12-12T10:00:00", "message": "Took longer than 300 seconds (slow satellite server)."}
    note = monsoon.failure_note(old, None)
    assert "300 seconds" not in note and "too slow" in note and "checks this district again" in note
    assert monsoon.failure_note(old, {"checked_at": "2026-12-13T00:00:00"}) == ""
