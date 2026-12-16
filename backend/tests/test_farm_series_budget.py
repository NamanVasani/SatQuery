"""farm_series.monthly_pictures: a slow month is left out after the time budget instead of holding the answer."""

import time
from datetime import date

import numpy as np

from app import farm_series as fs


def test_slow_month_is_left_out_after_the_budget(monkeypatch):
    items = [
        {"id": f"S2-{m:02d}", "properties": {"datetime": f"2023-{m:02d}-15T10:00:00Z", "eo:cloud_cover": 1}}
        for m in range(1, 13)
    ]
    monkeypatch.setattr(fs, "_search", lambda *a, **k: items)
    monkeypatch.setattr(fs.providers, "covers_box", lambda item, bbox: True)

    def read_scene(item, provider, bbox, w, h, pool):
        if item["id"] == "S2-06":
            time.sleep(3)  # a stuck archive tile
        ones = np.ones((h, w), dtype="float32")
        return ones * 0.5, ones * 0.2, ones.astype(bool)

    monkeypatch.setattr(fs, "read_scene", read_scene)
    started = time.monotonic()
    pictures, *_ = fs.monthly_pictures([-93.65, 42.0, -93.64, 42.01], date(2023, 12, 31), 12, 80, 0.5, budget_s=1.0)
    assert time.monotonic() - started < 2.5
    assert [p.ndvi is None for p in pictures].count(True) == 1 and pictures[5].ndvi is None
    # Without a budget every month waits (Farm health keeps its old behaviour).
    pictures, *_ = fs.monthly_pictures([-93.65, 42.0, -93.64, 42.01], date(2023, 12, 31), 12, 80, 0.5)
    assert all(p.ndvi is not None for p in pictures)
