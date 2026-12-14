"""WorldCover-trained Sentinel-2 land-cover model: dry soil and dusty trees are not built-up."""

import io

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_bounds

from app import landcover_s2, satellite_model

if not landcover_s2.MODEL_PATH.is_file():  # pragma: no cover
    pytest.skip("land-cover model file missing", allow_module_level=True)


def patch(values, size=64):
    """A uniform patch of six reflectances (B02,B03,B04,B08,B11,B12)."""
    return np.broadcast_to(np.array(values, "float32")[:, None, None], (6, size, size)).copy()


def classify(values):
    refl = patch(values)
    labels = landcover_s2.predict(refl, np.ones(refl.shape[1:], bool))
    return np.bincount(labels.ravel(), minlength=4).argmax()


def test_feature_stack_shape_and_finite():
    refl = np.random.default_rng(0).uniform(0, 0.4, (6, 32, 32)).astype("float32")
    clear = np.ones((32, 32), bool)
    clear[:5] = False
    f = landcover_s2.feature_stack(refl, clear)
    assert f.shape == (29, 32, 32) and np.isfinite(f).all()


def test_model_matches_its_card():
    _, card = landcover_s2.load()
    assert card["classes"] == list(satellite_model.CLASSES)
    assert 0 < card["holdout"]["precision"]["artificial_surface"] <= 1


@pytest.mark.parametrize(
    "name, values, expected",
    [
        ("green crop / grass", (0.03, 0.06, 0.04, 0.35, 0.20, 0.10), {0, 2}),
        ("dense forest", (0.02, 0.04, 0.02, 0.30, 0.13, 0.06), {2}),
        ("open water", (0.05, 0.06, 0.04, 0.02, 0.01, 0.01), {3}),
        ("dry ploughed soil", (0.10, 0.14, 0.20, 0.26, 0.36, 0.30), {0}),
    ],
)
def test_typical_surfaces(name, values, expected):
    assert classify(values) in expected, name


def test_analyze_multispectral_end_to_end():
    refl = patch((0.03, 0.06, 0.04, 0.35, 0.20, 0.10), 48)
    stack = np.concatenate([refl, np.ones((1, 48, 48), "float32")])
    buf = io.BytesIO()
    with rasterio.open(buf, "w", driver="GTiff", width=48, height=48, count=7, dtype="float32",
                       crs="EPSG:4326", transform=from_bounds(77, 28, 77.1, 28.1, 48, 48)) as dst:
        dst.write(stack)
    result = satellite_model.analyze_multispectral(buf.getvalue())
    shares = {c["label"]: c["fraction"] for c in result["classes"]}
    assert abs(sum(shares.values()) - 1) < 0.01
    assert shares["artificial_surface"] < 0.2
    assert "WorldCover" in result["model"]
    assert all(len(line) > 20 for line in result["limitations"])


def test_more_threads_give_identical_answers(monkeypatch):
    """The 4-thread speed-up (Dec 2026) must not change a single probability."""
    refl = np.random.default_rng(1).uniform(0, 0.4, (6, 48, 48)).astype("float32")
    clear = np.ones((48, 48), bool)
    monkeypatch.setattr(landcover_s2, "PREDICT_THREADS", 1)
    one = landcover_s2.probabilities(refl, clear)
    monkeypatch.setattr(landcover_s2, "PREDICT_THREADS", 4)
    assert np.array_equal(one, landcover_s2.probabilities(refl, clear))
