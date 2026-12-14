"""Faster analyses and quick preview pictures (14 Dec 2026).

Measured on the backup provider (Planetary Computer, ~0.8 MB/s link):
- a stalled band read waited for GDAL's 60 s timeout (Kenya 10 km: one read 67 s, the rest 0.4-12 s);
  now a second copy starts on a fresh connection and the first to finish wins,
- analysis numbers of big boxes (from about 24 km) read the 20 m overview: 4x fewer bytes,
- a quick 512 px preview (few scenes, coarse overview) is shown until the Full HD picture is ready.
"""

import asyncio
import threading
import time

import pytest
from pydantic import ValidationError

from app import providers
from app.models import ImageRequest
from tests.test_providers import BBOX, SCENE, client, offline, s2_item  # noqa: F401


def request(**extra):
    fields = dict(
        west=BBOX[0], south=BBOX[1], east=BBOX[2], north=BBOX[3],
        date_from="2026-11-01", date_to="2026-11-30", max_cloud_cover=20, width=1920, height=1920,
    )
    return ImageRequest(**{**fields, **extra})

VALS = {"B02": 1300, "B03": 1400, "B04": 1200, "B08": 4000, "B11": 2000}


def test_preview_is_small_only():
    assert request(width=512, height=512, preview=True).preview
    with pytest.raises(ValidationError):
        request(width=1920, height=1920, preview=True)
    with pytest.raises(ValidationError):
        request(width=512, height=512, preview=True, native=True)
    assert request().width == 1920 and not request().preview  # the result stays Full HD


def test_slow_read_gets_a_second_copy_and_the_faster_one_wins(monkeypatch):
    calls = []
    release = threading.Event()

    def fake(href, *args):
        calls.append(time.monotonic())
        if len(calls) == 1:
            release.wait(5)  # the stalled first connection
            return "slow"
        return "fast"

    monkeypatch.setattr(providers, "_download_fresh", fake)
    monkeypatch.setattr(providers, "hedge_after", lambda pixels: 0.05)
    src = type("Src", (), {"transform": providers.from_bounds(0, 0, 10, 10, 10, 10)})()
    started = time.monotonic()
    try:
        assert providers._download_hedged("x.tif", src, None, 0, 0, 10, 10, 1) == "fast"
    finally:
        release.set()
    assert len(calls) == 2 and time.monotonic() - started < 2


def test_normal_read_is_not_doubled(monkeypatch):
    calls = []
    monkeypatch.setattr(providers, "_download_fresh", lambda *a: calls.append(1) or "ok")
    src = type("Src", (), {"transform": providers.from_bounds(0, 0, 10, 10, 10, 10)})()
    assert providers._download_hedged("x.tif", src, None, 0, 0, 10, 10, 1) == "ok"
    assert calls == [1]


def test_hedge_waits_longer_for_bigger_reads():
    assert providers.hedge_after(1_000_000) == pytest.approx(18.0)  # a 10 km band at 10 m
    assert providers.hedge_after(9_300_000) > 90  # a 30 km band: big reads are slow, not stuck


def test_big_box_analysis_reads_the_20m_overview_but_pictures_keep_10m():
    def level(box_km: float, tolerance: float) -> int:
        target = box_km * 1000 / 1920  # metres per output pixel
        with providers.overview_tolerance(tolerance):
            return providers._overview_level(10.0, target, box_km * 100)

    assert level(30, providers.ANALYSIS_OVERVIEW_TOLERANCE) == 2  # 20 m data, 4x fewer bytes
    assert level(20, providers.ANALYSIS_OVERVIEW_TOLERANCE) == 1  # up to ~24 km: full 10 m
    assert level(30, 1.0) == 1  # pictures: full 10 m detail


def test_analysis_and_picture_reads_use_the_right_detail(tmp_path, monkeypatch):
    seen = []

    def fake_backup(self, provider, req, scene, bands, width, height, resampling="nearest"):
        seen.append(providers._overview_tolerance.get())
        raise providers.HTTPException(422, "stop here")

    monkeypatch.setattr(providers.ProviderClient, "_optical_backup", fake_backup)
    monkeypatch.setattr(providers, "provider_order", lambda optical=True: [providers.PLANETARY])
    c = client()
    for make in (
        lambda: c.band_data(request(), SCENE),
        lambda: c.index_data(request(), SCENE, "ndvi"),
        lambda: c.image(request(), SCENE),
    ):
        with pytest.raises(providers.HTTPException):
            asyncio.run(make())
    assert seen == [providers.ANALYSIS_OVERVIEW_TOLERANCE, providers.ANALYSIS_OVERVIEW_TOLERANCE, 1.0]


def test_preview_skips_gap_filling_and_reads_only_cloud_masks_of_cloudy_scenes(tmp_path, monkeypatch):
    items = [s2_item(tmp_path, f"s{i}", i, 9, VALS) for i in range(6)]  # all cloud: nothing fills
    searches = []
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: searches.append(a) or items)
    reads = []
    real = providers.read_window
    monkeypatch.setattr(providers, "read_window", lambda href, *a, **k: reads.append(href) or real(href, *a, **k))
    with pytest.raises(providers.HTTPException):
        client()._optical_backup(
            providers.PLANETARY, request(width=512, height=512, preview=True), SCENE, ("B04",), 64, 64
        )
    assert len(searches) == 1  # no second, wider search to fill gaps
    assert reads and all(href.endswith("-SCL.tif") for href in reads)  # no band of a cloudy scene


def test_preview_picture_is_made(tmp_path, monkeypatch):
    items = [s2_item(tmp_path, "a", 1, 4, VALS)]
    monkeypatch.setattr(providers, "optical_items", lambda *a, **k: items)
    monkeypatch.setattr(providers, "provider_order", lambda optical=True: [providers.PLANETARY])
    data, provenance = asyncio.run(client().image(request(width=512, height=512, preview=True), SCENE))
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and provenance.sources

