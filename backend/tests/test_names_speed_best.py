"""Local-script place names, Ask the Earth speed (cache, quick pass, time limits), monsoon reuse,
crop trends and PDF fonts for local names."""

import asyncio
import json
from datetime import date
from pathlib import Path

import pytest

from app import crop_atlas, main, models, monsoon, planet_chat, quota_guard
from app.names import city_label, city_local_name, country_local_name
from app.planet_chat import PlanetPlanner, run_job, sample_analyser

ROOT = Path(__file__).resolve().parents[2]


# ----------------------------------------------------------------------------- names


def test_builtin_lists_have_trusted_local_names_english_first():
    cities = json.loads((ROOT / "public/data/cities.geojson").read_text(encoding="utf-8"))
    by_name = {(f["properties"]["name"], f["properties"]["adm0name"]): f["properties"] for f in cities["features"]}
    assert by_name[("Ahmedabad", "India")]["name_local"] == "અમદાવાદ"
    assert by_name[("Karachi", "Pakistan")]["name_local"] == "کراچی"
    assert by_name[("Dubai", "United Arab Emirates")]["name_local"] == "دبي"
    assert "name_local" not in by_name[("London", "United Kingdom")]  # English-speaking: English only
    named = [f for f in cities["features"] if f["properties"].get("name_local")]
    assert len(named) >= 400 and "GeoNames" in cities["local_names_source"]
    countries = json.loads((ROOT / "public/data/countries.geojson").read_text(encoding="utf-8"))
    india = next(f["properties"] for f in countries["features"] if f["properties"]["NAME"] == "India")
    assert india["NAME_LOCAL"] == "भारत"


def test_server_city_labels():
    assert city_label("Ahmedabad", 23.023, 72.571) == "Ahmedabad (અમદાવાદ)"
    assert city_label("Karachi", 24.861, 67.010) == "Karachi (کراچی)"
    assert city_label("London", 51.507, -0.128) == "London"
    # Bhubaneswar has no trusted Odia name: never borrow neighbouring Cuttack's name.
    assert city_label("Bhubaneswar", 20.296, 85.825) == "Bhubaneswar"
    assert city_local_name(0.0, -140.0) == ""
    assert country_local_name("Pakistan") == "پاکستان"


def test_pdf_draws_gujarati_arabic_urdu_hindi_and_drops_undrawable():
    from app.report_pdf import _text

    for label in ("Ahmedabad (અમદાવાદ)", "Karachi (کراچی)", "Dubai (دبي)", "Delhi (दिल्ली)", "Chennai (சென்னை)"):
        assert _text(label) == label
    assert _text("Tokyo (東京都)") == "Tokyo"


def test_pdf_with_local_names_builds(tmp_path):
    from fpdf import FPDF

    from app.report_pdf import FONT, _setup_fonts, _text

    pdf = FPDF()
    _setup_fonts(pdf)
    pdf.add_page()
    pdf.set_font(FONT, size=12)
    for label in ("Ahmedabad (અમદાવાદ)", "Karachi (کراچی)", "Dubai (دبي)", "Delhi (दिल्ली)"):
        pdf.cell(text=_text(label), new_x="LMARGIN", new_y="NEXT")
    assert bytes(pdf.output())[:4] == b"%PDF"


# ----------------------------------------------------------------------------- Ask the Earth


def _plan():
    from tests.test_planet_chat import ollama

    p = PlanetPlanner(main.settings, transport=ollama(["Ahmedabad", "Surat", "Karachi"]))
    return asyncio.run(p.plan("Compare greenery loss in Ahmedabad, Surat and Karachi between 2020 and 2024"))


def _job(plan):
    return {
        "places": [
            {"name": p.name, "label": planet_chat.place_label(p), "place": p.model_dump(), "status": "waiting", "message": ""}
            for p in plan.places
        ],
        "message": "",
    }


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    quota_guard.reset()
    monkeypatch.setattr(main.settings, "satellite_quota_blocked_until", "")
    yield
    quota_guard.reset()


def test_preview_size_is_an_allowed_picture_size():
    assert planet_chat.PREVIEW_SIZE in models.ALLOWED_SIZES and planet_chat.FULL_SIZE == 1920


def test_quick_pass_then_full_detail_and_labels():
    plan = _plan()
    job = _job(plan)
    sizes = []

    async def measure(place, plan, size=1920):
        sizes.append(size)
        return await sample_analyser(place, plan, size)

    asyncio.run(run_job(job, plan, measure, "user:names-1"))
    assert job["status"] == "done"
    n = len(plan.places)
    assert sizes == [planet_chat.PREVIEW_SIZE] * n + [1920] * n
    assert all(r["detail"] == "full" for r in job["ranking"])
    labels = {r["label"] for r in job["ranking"]}
    assert "Ahmedabad (અમદાવાદ)" in labels and "Karachi (کراچی)" in labels
    assert "Finished" in job["progress"]


def test_repeat_question_is_served_from_cache_without_budget():
    plan = _plan()
    calls = []

    async def measure(place, plan, size=1920):
        calls.append(size)
        return await sample_analyser(place, plan, size)

    measure.cacheable = True
    asyncio.run(run_job(_job(plan), plan, measure, "user:names-2"))
    first_calls = len(calls)
    left = planet_chat.budget_status("user:names-2")["your_places_left_today"]
    again = _job(plan)
    asyncio.run(run_job(again, plan, measure, "user:names-2"))
    assert len(calls) == first_calls  # nothing measured again
    assert all(r.get("cached") for r in again["places"]) and again["status"] == "done"
    assert planet_chat.budget_status("user:names-2")["your_places_left_today"] == left


def test_slow_place_times_out_and_keeps_quick_estimate(monkeypatch):
    monkeypatch.setattr(planet_chat, "FULL_TIMEOUT_SECONDS", 0.05)
    plan = _plan()
    job = _job(plan)

    async def measure(place, plan, size=1920):
        if size == 1920:
            await asyncio.sleep(1)
        return await sample_analyser(place, plan, size)

    asyncio.run(run_job(job, plan, measure, "user:names-3"))
    assert job["status"] == "done" and len(job["ranking"]) == len(plan.places)
    assert all(r["detail"] == "quick" for r in job["ranking"])
    assert "quick estimate" in job["summary"]
    assert all("did not finish" in r["message"] for r in job["places"])


def test_quick_pass_timeout_marks_failed_with_plain_message(monkeypatch):
    monkeypatch.setattr(planet_chat, "PREVIEW_TIMEOUT_SECONDS", 0.05)
    plan = _plan()
    job = _job(plan)

    async def measure(place, plan, size=1920):
        await asyncio.sleep(1)

    asyncio.run(run_job(job, plan, measure, "user:names-4"))
    assert job["status"] == "stopped"
    assert all(r["status"] == "failed" and "longer than" in r["message"] for r in job["places"])


# ----------------------------------------------------------------------------- monsoon

JULY = date(2026, 7, 15)


def test_monsoon_repeat_run_same_week_reuses_results(monkeypatch):
    from pydantic import SecretStr

    monkeypatch.setattr(main.settings, "monsoon_months", "6,7,8,9")
    monkeypatch.setattr(main.settings, "monsoon_max_checks_per_week", 40)
    monkeypatch.setattr(main.settings, "cdse_client_id", "test-id")
    monkeypatch.setattr(main.settings, "cdse_client_secret", SecretStr("test-secret"))
    calls = []

    async def check(bbox):
        calls.append(bbox)
        await asyncio.sleep(0.01)
        return {"flooded_km2": 1.0, "flooded_share": 0.01, "analysed_km2": 100.0, "latest_date": "2026-07-14"}

    n = len(monsoon.load_districts()["districts"])
    day = date(2026, 8, 12)  # a week no other test uses
    first = asyncio.run(monsoon.run_monsoon("admin", checker=check, today=day))
    assert first["status"] == "done" and len(calls) == n
    again = asyncio.run(monsoon.run_monsoon("admin", checker=check, today=day))
    assert again["status"] == "done" and len(calls) == n and again["checks_used"] == 0
    assert monsoon.latest_view(day)["running"] is None


def test_monsoon_district_timeout(monkeypatch):
    from pydantic import SecretStr

    monkeypatch.setattr(main.settings, "monsoon_months", "6,7,8,9")
    monkeypatch.setattr(main.settings, "monsoon_max_checks_per_week", 2)
    monkeypatch.setattr(main.settings, "cdse_client_id", "test-id")
    monkeypatch.setattr(main.settings, "cdse_client_secret", SecretStr("test-secret"))
    monkeypatch.setattr(monsoon, "DISTRICT_TIMEOUT_SECONDS", 0.05)

    async def slow(bbox):
        await asyncio.sleep(1)

    run = asyncio.run(monsoon.run_monsoon("admin", checker=slow, today=date(2026, 9, 2)))
    assert run["status"] == "partial" and run["checks_used"] == 2


def test_monsoon_labels_use_local_names():
    props = {f["properties"]["id"]: f["properties"] for f in monsoon.latest_view(JULY)["features"]}
    assert any(p["label"] == "Mumbai (मुंबई)" for p in props.values())


# ----------------------------------------------------------------------------- crop trends


def test_crop_trend_is_real_fao_series_for_country():
    t = crop_atlas.trend("rice", "IND")
    assert t and t["first_year"] == 2000 and t["last_year"] >= 2023
    first = t["rows"][0]
    assert 40e6 < first["area_ha"] < 50e6  # FAOSTAT: India rice ~44.7 Mha in 2000
    assert t["production_change_percent"] > 0 and "FAOSTAT" in t["source"]
    assert crop_atlas.trend("rice", "XXX") is None
    result = crop_atlas.analyse("wheat", "IND")
    assert result["trend"]["rows"] and "trend" in result["sources"]


def test_trend_never_fills_gaps():
    data = json.loads((crop_atlas.DATA_DIR / "trends.json").read_text())
    for crop, countries in data["data"].items():
        for code, (area, prod) in countries.items():
            assert len(area) == len(prod) == len(data["years"])

