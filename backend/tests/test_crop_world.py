"""Worldwide crop map (Farms & crops -> Which crop): features, the live answer and the API checks."""

import base64
import io
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import crop_world as cw
from app import main
from app.farm_series import MonthPicture

MONTHS = [f"2023-{m:02d}" for m in range(1, 13)]
# Typical maize curve in the US corn belt (median of CDL 2023 fields, Iowa).
MAIZE = [0.2, 0.19, 0.18, 0.2, 0.2, 0.8, 0.89, 0.85, 0.63, 0.22, 0.19, 0.2]


def test_calendar_order_shifts_the_southern_hemisphere():
    north = cw.calendar_order(MONTHS, 42.0)
    south = cw.calendar_order(MONTHS, -13.0)
    assert [MONTHS[i] for i in north][:2] == ["2023-01", "2023-02"]
    assert [MONTHS[i] for i in south][:2] == ["2023-07", "2023-08"]  # July is "January" south of the equator
    window = [f"2022-{m:02d}" for m in range(7, 13)] + [f"2023-{m:02d}" for m in range(1, 7)]
    assert [window[i][5:] for i in cw.calendar_order(window, 10.0)] == [f"{m:02d}" for m in range(1, 13)]


def test_fill_gaps_is_circular():
    row = np.array([[np.nan, 0.2, np.nan, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.6]], dtype="float32")
    filled = cw.fill_gaps(row)
    assert np.isfinite(filled).all()
    assert abs(filled[0, 0] - 0.4) < 1e-6  # between December (0.6) and February (0.2)
    assert abs(filled[0, 2] - 0.3) < 1e-6


def test_features_have_the_documented_columns():
    ndvi = np.array([MAIZE, MAIZE], dtype="float32")
    ndmi = ndvi / 3
    priors = cw.priors_at(np.array([-93.6, -93.6]), np.array([42.0, 42.0]))
    rows = cw.features(ndvi, ndmi, MONTHS, np.array([42.0, 42.0]), priors)
    assert rows.shape == (2, len(cw.FEATURE_NAMES))
    named = dict(zip(cw.FEATURE_NAMES, rows[0]))
    assert named["ndvi_max"] == pytest.approx(0.89) and named["seasons"] == 1 and named["green_months"] == 4
    assert named["prior_maize"] > named["prior_rice"]  # Iowa grows maize, not rice


def test_priors_know_the_world_crop_mix():
    mix = dict(zip(cw.PRIOR_GROUPS, cw.priors_at(np.array([-93.6, 80.9, 1.75]), np.array([42.0, 26.8, 48.25])).T))
    assert mix["maize"][0] > 2 and mix["rice"][1] > 2 and mix["wheat_barley"][2] > 3


def fake_pictures(h=30, w=30, curve=MAIZE, cloudy=()):
    pics = []
    for k, month in enumerate(MONTHS):
        if k in cloudy:
            pics.append(MonthPicture(month, None, None, None))
            continue
        ndvi = np.full((h, w), curve[k], dtype="float32")
        pics.append(MonthPicture(month, f"S2-{month}", date(2023, k + 1, 15), 5.0, ndvi, ndvi / 3, np.ones((h, w), bool), "planetary"))
    return pics, w, h, 10.0, "planetary"


IOWA = [-93.65, 42.0, -93.6, 42.04]  # ~4 km: area mode


def test_classify_box_maps_only_farmland_in_full_hd():
    half = lambda bbox, w, h: np.tile(np.arange(w) < w // 2, (h, 1))  # noqa: E731
    result = cw.classify_box(IOWA, date(2023, 12, 31), half, pictures=fake_pictures())
    assert result["area_mode"] and result["farmland_share"] == 0.5
    assert result["classified_share"] == pytest.approx(0.5, abs=0.02)
    image = Image.open(io.BytesIO(base64.b64decode(result["map_png"])))
    assert image.size[0] == 1920 and image.mode == "RGBA"
    assert np.array(image)[:, -40:, 3].max() == 0  # the non-farmland half stays clear
    assert sum(s["share"] for s in result["shares"]) + result["unsure_share"] == pytest.approx(1.0, abs=0.01)
    probs = [p["probability"] for p in result["centre"]["probabilities"]]
    assert probs == sorted(probs, reverse=True) and abs(sum(probs) - 1) < 0.01
    assert "Jul 2023" in result["season"]


def test_cloudy_year_gives_no_answer_instead_of_a_guess():
    cloudy = tuple(range(9))  # only 3 clear months
    result = cw.classify_box(IOWA, date(2023, 12, 31), lambda *a: None, pictures=fake_pictures(cloudy=cloudy))
    assert result["shares"] == [] and result["centre"] is None and result["classified_share"] == 0


def test_api_checks_box_and_year():
    api = TestClient(main.app)
    if True:
        big = api.post("/api/crop-map/area", json=dict(west=-94.0, south=42.0, east=-93.4, north=42.6))
        assert big.status_code == 422 and "30 km" in big.text
        future = api.post("/api/crop-map/area", json=dict(west=-93.65, south=42.0, east=-93.6, north=42.04, year=2100))
        assert future.status_code == 422 and "finished year" in future.text
        card = api.get("/api/crop-map/model")
        assert card.status_code == 200 and len(card.json()["per_country"]) >= 5


def test_local_mix_removes_crops_nobody_grows_here():
    # Kenya-like mix: lots of maize, no rice. The model alone leans to rice; the local mix flips it to maize.
    prior = np.log1p(np.array([[17.0, 0, 0, 0.2, 0.3, 1.4, 0, 6.7, 25.6]], dtype="float32"))
    raw = np.full((1, len(cw.CLASSES)), 0.02)
    raw[0, cw.CLASSES.index("rice")] = 0.5
    raw[0, cw.CLASSES.index("maize")] = 0.34
    raw /= raw.sum()
    out = cw.fuse(raw, prior, power=1.5, other=0.25, eps=0.05)
    assert cw.CLASSES[int(out.argmax())] == "maize" and out.sum() == pytest.approx(1.0)


def test_temperature_softens_overconfident_answers():
    p = np.array([[0.9, 0.05, 0.05]])
    assert cw.temper(p, 2.0)[0, 0] < 0.9 and cw.temper(p, 1.0)[0, 0] == pytest.approx(0.9)


def test_near_training_uses_the_training_boxes():
    card = {"training_boxes": [[0.0, 0.0]], "near_km": 300}
    assert not cw.near_training(-93.6, 42.0, card) and cw.near_training(1.0, 1.0, card)


def test_known_country_threshold_overrides_the_regime_threshold():
    card = {"fusion": {"power": 1.0, "other": 0.25, "eps": 0.05},
            "calibration": {"near": {"temperature": 1.0, "threshold": 0.75, "country_thresholds": {"DEU": 0.45}},
                            "far": {"temperature": 1.0, "threshold": 0.65}}}
    raw = np.full((1, len(cw.CLASSES)), 1.0 / len(cw.CLASSES))
    prior = np.zeros((1, len(cw.PRIOR_GROUPS) + 1), dtype="float32")
    assert cw.calibrated(raw, prior, card, True, "DEU")[1] == 0.45
    assert cw.calibrated(raw, prior, card, True, "USA")[1] == 0.75  # no own threshold: the regime's
    assert cw.calibrated(raw, prior, card, False, "DEU")[1] == 0.65  # far away: never the country's


def test_live_answer_reports_top3_reasons_and_reliability():
    result = cw.classify_box(IOWA, date(2023, 12, 31), None, pictures=fake_pictures(cloudy=(0, 1, 2, 3, 4, 5, 6)))
    centre = result["centre"]
    assert centre is not None and len(centre["top3"]) == 3
    assert not centre["sure"] and "few_clear_months" in centre["reasons"]  # only 5 clear months
    assert result["near_training"] is True  # Iowa has surveyed training fields
    assert set(result["reliability"]) >= {"answered_accuracy", "answered_share", "top3_accuracy"}
    assert "total_s" in result["timings"]


def late_pictures(late):
    pics, w, h, pixel, provider = fake_pictures(cloudy=late)
    for k in late:
        pics[k].late = True
    return pics, w, h, pixel, provider


def test_slow_archive_is_never_told_as_no_crop():
    with pytest.raises(cw.SlowArchive, match="try again"):
        cw.classify_box(IOWA, date(2023, 12, 31), None, pictures=late_pictures(tuple(range(9))))


def test_an_answer_with_a_month_missing_says_so():
    result = cw.classify_box(IOWA, date(2023, 12, 31), None, pictures=late_pictures((0,)))
    assert result["incomplete"] and result["missing_months"] == ["Jan 2023"] and "Jan 2023" in result["note"]
    full = cw.classify_box(IOWA, date(2023, 12, 31), None, pictures=fake_pictures())
    assert not full["incomplete"] and full["missing_months"] == [] and full["note"] == ""


def test_only_complete_answers_are_saved(monkeypatch, tmp_path):
    monkeypatch.setattr(cw, "CACHE_DIR", tmp_path)
    answers = [{"incomplete": True, "n": 1}, {"incomplete": False, "n": 2}, {"incomplete": False, "n": 3}]
    monkeypatch.setattr(cw, "classify_box", lambda *a, **k: answers.pop(0))
    end = date(2023, 12, 31)
    assert [cw.classify_box_cached(IOWA, end)["n"] for _ in range(3)] == [1, 2, 2]


def test_answers_saved_before_the_fix_are_not_used(monkeypatch):
    new = cw.cache_key(IOWA, date(2023, 12, 31))
    monkeypatch.setattr(cw, "CACHE_VERSION", 1)
    assert cw.cache_key(IOWA, date(2023, 12, 31)) != new


def test_page_gets_a_try_again_message(monkeypatch):
    def slow(*_args):
        raise cw.SlowArchive(cw.SLOW_ARCHIVE.format(read=3))

    monkeypatch.setattr(cw, "classify_box_cached", slow)
    monkeypatch.setattr(main.settings, "auth_required", False)
    reply = TestClient(main.app).post("/api/crop-map/area", json=dict(west=-93.65, south=42.0, east=-93.6, north=42.04))
    assert reply.status_code == 503 and "slow right now" in reply.json()["detail"]
