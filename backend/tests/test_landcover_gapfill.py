"""Land cover had black blocks: a whole Sentinel-2 tile of a big box stayed empty.

Root cause: the backup mosaic read only the first 8 of 20 catalogue scenes; for a box over
several tiles those 8 could all come from the same tiles, so the other tile was never read.
"""

from datetime import datetime, timedelta, timezone

import numpy as np

from app import providers
from tests.test_providers import BBOX, SCENE, client, offline, request, write_cog  # noqa: F401

BANDS = ("B04", "B08")
WEST, SOUTH, EAST, NORTH = BBOX
MID = (WEST + EAST) / 2


def half_item(tmp_path, name, side, day="2026-11-27T05:41:59Z"):
    """A scene whose footprint (and pixels) cover only the west or east half of the box."""
    if side == "west":
        bounds = (WEST - 0.04, SOUTH - 0.04, MID, NORTH + 0.04)
    else:
        bounds = (MID, SOUTH - 0.04, EAST + 0.04, NORTH + 0.04)
    w, s, e, n = bounds
    assets = {
        b: {"href": write_cog(tmp_path / f"{name}-{b}.tif", 2000, bounds=bounds), "raster:bands": [{"scale": 0.0001, "offset": 0}]}
        for b in BANDS
    }
    assets["SCL"] = {"href": write_cog(tmp_path / f"{name}-SCL.tif", 4, "uint8", bounds=bounds)}
    return {
        "id": name,
        "collection": "sentinel-2-l2a",
        "bbox": [w, s, e, n],
        "geometry": {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]},
        "properties": {"datetime": day, "eo:cloud_cover": 0},
        "assets": assets,
    }


def test_many_scenes_of_one_tile_do_not_starve_the_other_tile(tmp_path, monkeypatch):
    # 12 west-half scenes rank first (more than the old cap of 8), the east-half scene comes last.
    items = [half_item(tmp_path, f"west{i}", "west") for i in range(12)] + [half_item(tmp_path, "east", "east")]
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: items)
    values, mask, sources, *_ = client()._optical_backup(providers.PLANETARY, request(), SCENE, BANDS, 128, 128)
    assert mask.all(), f"{(~mask).mean():.0%} of the box left empty"
    # The other 11 west scenes cannot fill anything once the west half is done: never downloaded.
    assert [s["id"] for s in sources] == ["west0", "east"]
    assert np.isfinite(values["B04"]).all()


def test_gaps_are_filled_from_other_dates_the_user_allowed(tmp_path, monkeypatch):
    near = [half_item(tmp_path, "near-west", "west")]
    far = near + [half_item(tmp_path, "far-east", "east", day="2026-11-02T05:41:59Z")]
    windows = []

    def catalogue(provider, bbox, start, end, max_cloud, limit=20):
        windows.append((start, end))
        return near if end - start <= timedelta(days=40) else far

    monkeypatch.setattr(providers, "optical_items", catalogue)
    req = request().model_copy(update={"date_from": datetime(2026, 7, 1).date()})
    _, mask, sources, start, end = client()._optical_backup(providers.PLANETARY, req, SCENE, BANDS, 128, 128)
    assert mask.all()
    assert [s["id"] for s in sources] == ["near-west", "far-east"]
    assert len(windows) == 2 and start < windows[0][0]  # provenance window widened to the date used


def test_no_second_search_when_box_is_already_full(tmp_path, monkeypatch):
    items = [half_item(tmp_path, "w", "west"), half_item(tmp_path, "e", "east")]
    calls = []
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: calls.append(1) or items)
    _, mask, *_ = client()._optical_backup(providers.PLANETARY, request(), SCENE, BANDS, 128, 128)
    assert mask.all() and len(calls) == 1


def test_catalogue_asks_for_enough_scenes_for_big_boxes():
    assert providers.OPTICAL_SEARCH_LIMIT >= 100
    assert providers.MAX_OPTICAL_ITEMS >= 16
