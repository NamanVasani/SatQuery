"""Extra "My places" checks: new flooding (Sentinel-1 radar) and night lights drop (NASA, free).

Both are kept cheap on purpose:

* Flooding: the Copernicus *catalogue* (free) is asked for a radar pass newer than the last one
  checked. Only then two small 256 x 256 radar pictures are processed (latest pass + a dry-season
  reference of the same place) with the Flood check page's rules (``flood_check.classify_flood``,
  without the slower terrain and dry-ground steps). An alert is made when at least 1% of the place
  is newly under water and that share grew by at least 1 point since the last check.
* Night lights: NASA Black Marble daily pictures from NASA GIBS (free, no key, no Copernicus
  quota). The median of the newest three clear nights is compared with the value saved at the
  previous check; a drop of 30% or more in a place that was lit creates an alert (possible power
  cut). NASA publishes these corrected pictures several weeks late, so this alert is late too.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from . import heavy_work
from .flood_check import box_smooth, classify_flood, dry_season_window
from .models import ImageRequest, SearchParams
from .nightlights import BLACKOUT_DROP, GibsSource

# id -> (label shown to people, unit of the saved value)
EXTRA_QUESTIONS: dict[str, tuple[str, str]] = {
    "flood": ("New flooding (radar)", "%"),
    "night_lights": ("Night lights drop (power cut)", "nW/cm²/sr"),
}

FLOOD_GRID = 256
FLOOD_RECENT_DAYS = 24
FLOOD_ALERT_SHARE = 1.0  # % of the place newly under water
FLOOD_ALERT_RISE = 1.0  # points more than at the previous check
NIGHT_GRID = 128
# NASA's corrected daily night picture (moonlight and angle corrected) arrives weeks late (about
# 5-6 weeks in Dec 2026), so the newest available nights are searched a week at a time, up to ~10 weeks back.
NIGHT_FIRST_OFFSET = 2
NIGHT_BATCH_DAYS = 7
NIGHT_MAX_OFFSET = 72
NIGHT_MIN_NIGHTS = 2
NIGHT_LIT_FLOOR = 0.5  # nW/cm²/sr: darker places are too dim to call a "drop"
NIGHT_MIN_VALID = 0.3


def _result(state: str, message: str, processed: int = 0, value: float | None = None, alert=None, **extra):
    return {
        "state": state,
        "message": message,
        "processed": processed,
        "value": value,
        "alert": alert,
        **extra,
    }


def _sar_request(bbox: list[float], first: date, last: date) -> ImageRequest:
    west, south, east, north = bbox
    return ImageRequest.model_construct(
        west=west, south=south, east=east, north=north, date_from=first, date_to=last,
        max_cloud_cover=100, width=FLOOD_GRID, height=FLOOD_GRID, scene_id=None, render="true_color",
    )  # fmt: skip


def flood_alert(before: float | None, now: float) -> bool:
    """New flooding: enough of the place is newly wet and it is more than last time."""
    if now < FLOOD_ALERT_SHARE:
        return False
    return before is None or now - before >= FLOOD_ALERT_RISE


async def check_flood(
    client, place: dict, previous: dict, last_pass_id: str | None, reserve: Callable[[int], bool], today: date
) -> dict:
    """One flood check. ``reserve(n)`` books n processing requests from the daily allowance."""
    west, south, east, north = place["bbox"]
    params = SearchParams(
        west=west, south=south, east=east, north=north,
        date_from=today - timedelta(days=FLOOD_RECENT_DAYS), date_to=today, max_cloud_cover=100,
    )  # fmt: skip
    recent = await client.search_sar(params)
    if not recent:
        return _result("no_new_scene", f"Flooding: no radar pass in the last {FLOOD_RECENT_DAYS} days.")
    now_scene = max(recent, key=lambda s: s.datetime)
    if now_scene.id == last_pass_id:
        return _result("no_new_scene", "Flooding: no new radar pass since the last check.")
    ref_first, ref_last = dry_season_window(now_scene.datetime.date(), (south + north) / 2, (west + east) / 2)
    reference = await client.search_sar(
        params.model_copy(update={"date_from": ref_first, "date_to": ref_last})
    )
    if not reference:
        return _result("no_new_scene", "Flooding: no dry-season radar picture to compare with.")
    if not reserve(2):
        return _result("capped", "Flooding: today's satellite allowance for watching is used up.")
    ref_scene = reference[0]
    (vv_now, _, mask_now, _), (vv_ref, _, mask_ref, _) = await asyncio.gather(
        client.sar_data(_sar_request(place["bbox"], params.date_from, today), now_scene),
        client.sar_data(_sar_request(place["bbox"], ref_first, ref_last), ref_scene),
    )
    valid = mask_now & mask_ref
    if valid.mean() < 0.2:
        return _result(
            "too_cloudy",
            "Flooding: the radar pass covered too little of this place.",
            2,
            pass_id=now_scene.id,
        )
    smooth_now, smooth_ref = box_smooth(vv_now, mask_now), box_smooth(vv_ref, mask_ref)
    valid &= np.isfinite(smooth_now) & np.isfinite(smooth_ref)
    maps = classify_flood(smooth_now, smooth_ref, valid)
    analysed = max(1, int(maps["analysed"].sum()))
    share = round(float(maps["new_water"].sum()) / analysed * 100, 2)
    pass_date = now_scene.datetime.date().isoformat()
    before = previous.get("flood")
    alert = None
    if flood_alert(None if before is None else float(before), share):
        alert = (
            "rise",
            "New flooding",
            f"Radar shows {share:.1f}% of the place newly under water on {pass_date} "
            f"(compared with dry-season radar from {ref_scene.datetime.date().isoformat()}"
            + ("" if before is None else f"; it was {float(before):.1f}% at the last check")
            + "). Check local news and official warnings.",
            pass_date,
        )
    text = f"Flooding: {share:.1f}% newly wet (radar of {pass_date})."
    return _result("ok", text, 2, share, alert, pass_id=now_scene.id)


_source: Optional[GibsSource] = None


def _gibs() -> GibsSource:
    global _source
    if _source is None:
        _source = GibsSource(Path(__file__).resolve().parents[1] / "data" / "cache" / "nightlights_free")
    return _source


def default_fetch_night(day: date, bbox: list[float]) -> np.ndarray | None:
    return _gibs()._day(day, bbox, NIGHT_GRID, NIGHT_GRID)


def night_drop(before: float | None, now: float) -> float | None:
    """The drop (0-1) when it is big enough to alert on, else None."""
    if before is None or before < NIGHT_LIT_FLOOR:
        return None
    drop = (before - now) / before
    return drop if drop >= BLACKOUT_DROP else None


async def check_night_lights(
    place: dict,
    previous: dict,
    today: date,
    fetch: Callable[[date, list[float]], np.ndarray | None] | None = None,
) -> dict:
    fetch = fetch or default_fetch_night
    usable: list[tuple[date, np.ndarray]] = []
    for start in range(NIGHT_FIRST_OFFSET, NIGHT_MAX_OFFSET, NIGHT_BATCH_DAYS):
        days = [today - timedelta(days=start + n) for n in range(NIGHT_BATCH_DAYS)]
        grids = await asyncio.gather(*(heavy_work.in_thread(fetch, day, place["bbox"]) for day in days))
        usable += [
            (d, g) for d, g in zip(days, grids) if g is not None and np.isfinite(g).mean() >= NIGHT_MIN_VALID
        ]
        if len(usable) >= 3:
            break
    if len(usable) < NIGHT_MIN_NIGHTS:
        return _result(
            "no_new_scene",
            "Night lights: NASA has no clear night pictures of this place from the last 10 weeks.",
        )
    usable = usable[:3]  # the three most recent clear nights
    with np.errstate(all="ignore"):
        value = round(float(np.nanmean(np.nanmedian(np.stack([g for _, g in usable]), axis=0))), 3)
    newest = usable[0][0].isoformat()
    before = previous.get("night_lights")
    drop = night_drop(None if before is None else float(before), value)
    alert = None
    if drop is not None:
        alert = (
            "drop",
            "Night lights dropped",
            f"Night-time brightness fell {drop * 100:.0f}% (from {float(before):.2f} to {value:.2f} nW/cm²/sr, "
            f"nights up to {newest}). This can mean a power cut; clouds or smoke can also dim it.",
            newest,
        )
    return _result(
        "ok", f"Night lights: {value:.2f} nW/cm²/sr (newest NASA nights up to {newest}).", 0, value, alert
    )
