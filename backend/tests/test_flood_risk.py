"""Flood-risk API and the shipped model files (backend/models/flood_risk)."""

import json

import numpy as np
from fastapi.testclient import TestClient

from app import flood_risk
from app.main import app
from ml.flood_risk.predict import load_model, probability, raw_probability

client = TestClient(app)
MAJULI = [94.0, 26.8, 94.5, 27.2]  # Brahmaputra river island, floods most years


def test_regions_lists_seven_india_regions_with_scores():
    body = client.get("/api/flood-risk/regions").json()
    ids = {r["id"] for r in body["regions"]}
    assert ids == {"assam", "bihar", "kerala", "gujarat", "east_up", "west_bengal", "odisha"}
    assert all("(" in r["name"] for r in body["regions"])  # every region has a plain name
    assert 0.5 < body["model"]["roc_auc"] <= 1
    assert any("not a forecast" in c for c in body["caveats"])


def test_area_returns_overlay_shares_and_reasons():
    r = client.post("/api/flood-risk/area", json={"bbox": MAJULI})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["region"] == "assam"
    assert body["overlay_png"].startswith("data:image/png;base64,")
    total = body["share_high"] + body["share_medium"] + body["share_low"]
    assert abs(total - 1) < 1e-3
    assert body["level"] in {"low", "medium", "high"}
    assert 1 <= len(body["reasons"]) <= 5
    assert all(set(x) >= {"label", "direction", "area_value"} for x in body["reasons"])
    assert body["cells"] > 100


def test_river_island_is_riskier_than_hills():
    island = client.post("/api/flood-risk/area", json={"bbox": MAJULI}).json()
    hills = client.post("/api/flood-risk/area", json={"bbox": [76.9, 10.0, 77.2, 10.3]}).json()  # Munnar hills, Kerala
    assert island["mean_probability"] > hills["mean_probability"]


def test_outside_regions_and_bad_boxes_are_refused():
    assert client.post("/api/flood-risk/area", json={"bbox": [2.0, 48.0, 2.5, 48.5]}).status_code == 404
    assert client.post("/api/flood-risk/area", json={"bbox": [94.5, 26.8, 94.0, 27.2]}).status_code == 422
    assert client.post("/api/flood-risk/area", json={"bbox": [88.0, 22.0, 95.0, 28.0]}).status_code == 422
    assert client.post("/api/flood-risk/area", json={"bbox": [1, 2, 3]}).status_code == 422


def test_shipped_model_reproduces_lightgbm_without_lightgbm():
    model = load_model(flood_risk.MODEL_DIR / "model.json")
    X = np.array(model["check"]["X"], dtype="float64")
    assert np.allclose(raw_probability(model, X), model["check"]["raw_probability"], atol=1e-6)
    p = probability(model, X)
    assert ((p >= 0) & (p <= 1)).all()


def test_metrics_include_baseline_and_spatial_split():
    m = json.loads((flood_risk.MODEL_DIR / "metrics.json").read_text())
    assert "spatial blocks" in m["split"]
    for key in ("baseline_hand_rule", "baseline_logistic_regression", "lightgbm_calibrated", "region_transfer", "per_region"):
        assert key in m


def test_v2_beats_v1_and_hand_rule_on_held_out_regions():
    import json
    from pathlib import Path

    cmp = json.loads((Path(__file__).resolve().parents[1] / "models/flood_risk/region_comparison.json").read_text())
    s = cmp["summary"]
    assert s["keep_v2"] is True
    assert s["bihar_new_auc"] > s["bihar_rule_auc"] > s["bihar_old_auc"]
    assert s["mean_auc_first_four_new"] > s["mean_auc_first_four_old"]
    for region, row in cmp["regions"].items():
        assert row["new_auc"] > row["rule_auc"], region


def test_every_model_input_has_plain_words():
    from app import flood_risk

    grid = flood_risk.load_grid()
    assert set(map(str, grid["features"])) <= set(flood_risk.FEATURE_TEXT)


def test_broad_relief_marks_the_lowest_ground_of_a_wide_plain():
    import numpy as np
    from ml.flood_risk.features import BROAD_RELIEF, add_broad_relief

    elev = np.full((60, 60), 50.0, dtype="float32")
    elev[:, 25:35] = 40.0  # a wide, low valley floor
    X = np.stack([elev, np.zeros_like(elev)])
    out, names = add_broad_relief(X, ["elevation_m", "slope_deg"])
    assert names[2:] == [n for n, _, _ in BROAD_RELIEF]
    relief_27 = out[names.index("relief_27km_m")]
    below_mean = out[names.index("below_mean_27km_m")]
    assert relief_27[30, 30] == 0 and relief_27[30, 15] == 10 and relief_27[30, 0] == 0  # 0 = lowest ground within the window
    assert below_mean[30, 30] < 0 < below_mean[30, 15]
