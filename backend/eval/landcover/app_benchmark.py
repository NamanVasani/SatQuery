"""Measure the land-cover module the way the app runs it, old pipeline vs new.

old = download six bands on the 1920 x 1920 Full HD grid and classify every pixel there.
new = the same Full HD download, resampled to the training grid (about 28 m per pixel), classified,
      and its class probabilities smoothly upsampled back to 1920 (exactly what the app now runs).
Both are compared with ESA WorldCover 2021 on the same 1920 grid. Only the free Microsoft
Planetary Computer is used, one box at a time with pauses (gentle on the live app).

Run from backend/:  python -m eval.landcover.app_benchmark  -> eval/landcover/app_benchmark.json
"""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import numpy as np

from app import landcover_s2 as L
from app import providers as P

from .build_dataset import BANDS, HERE, PLACES, bbox_of
from .common import labels_from_wc, metrics

FULL = 1920
WINDOW = ("2021-09-15", "2021-12-15")
DEFAULT = ["delhi", "ludhiana", "nairobi", "dubai", "sao_paulo", "berlin", "madrid", "kenya_farm"]


def fetch(items, bbox, width, height):
    values = {b: np.full((height, width), np.nan, dtype="float32") for b in BANDS}
    mask = np.zeros((height, width), dtype=bool)
    P.fill_optical(
        items, P.PLANETARY, BANDS, bbox, width, height, "nearest", values, mask, [], stop_fraction=0.15
    )
    refl = np.stack([np.where(mask, np.nan_to_num(values[b]), 0) for b in BANDS]).astype("float32")
    return refl, mask


def worldcover_full(bbox):
    from . import build_dataset as B

    old, B.SIZE = B.SIZE, FULL
    try:
        return B.worldcover(bbox)
    finally:
        B.SIZE = old


def run(place):
    bbox = bbox_of(place["lat"], place["lon"])
    start, end = (datetime.fromisoformat(d).replace(tzinfo=timezone.utc) for d in WINDOW)
    items = P.optical_items(P.PLANETARY, bbox, start, end, 20, 40)[:2]
    truth = labels_from_wc(worldcover_full(bbox))
    t = time.perf_counter()
    refl, clear = fetch(items, bbox, FULL, FULL)
    old_dl = time.perf_counter() - t
    t = time.perf_counter()
    old = L.predict(refl, clear)
    old_cpu = time.perf_counter() - t
    # new = the deployed path: the SAME Full HD download, classified on the training grid.
    gw, gh = L.model_grid(bbox)
    new_dl = old_dl
    t = time.perf_counter()
    new = L.predict_for_bbox(refl, clear, bbox)
    new_cpu = time.perf_counter() - t
    del refl
    ok = clear & (truth != 255)
    out = {
        "place": place["id"],
        "country": place["country"],
        "grid": [gw, gh],
        "clear": round(float(clear.mean()), 3),
    }
    for name, pred, dl, cpu in (("old", old, old_dl, old_cpu), ("new", new, new_dl, new_cpu)):
        m = metrics(truth[ok], pred[ok])
        out[name] = {
            "download_s": round(dl, 1),
            "classify_s": round(cpu, 1),
            "pixel_accuracy": round(m["pixel_accuracy"], 4),
            "built_up_share": m["pred_share"]["artificial_surface"],
            "built_up_iou": m["iou"]["artificial_surface"],
            "confusion": m["confusion"],
        }
    out["worldcover_built_up_share"] = metrics(truth[ok], old[ok])["true_share"]["artificial_surface"]
    return out


if __name__ == "__main__":
    P._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cog")
    wanted = sys.argv[1:] or DEFAULT
    path = HERE / "app_benchmark.json"
    done = json.loads(path.read_text()) if path.exists() else {}
    for place in [p for p in PLACES if p["id"] in wanted]:
        if place["id"] in done.get("per_place", {}):
            continue
        try:
            row = run(place)
        except Exception as exc:  # a cloudy or failing box is reported, not hidden
            row = {"place": place["id"], "error": f"{type(exc).__name__}: {exc}"[:200]}
        print(
            json.dumps(
                {k: v for k, v in row.items() if k not in ("old", "new")}
                | {
                    k: {kk: vv for kk, vv in row[k].items() if kk != "confusion"}
                    for k in ("old", "new")
                    if k in row
                }
            ),
            flush=True,
        )
        done.setdefault("per_place", {})[place["id"]] = row
        path.write_text(json.dumps(done, indent=1))
        time.sleep(5)
    rows = [r for r in done["per_place"].values() if "old" in r]
    if rows:

        def pooled(k):
            cm = np.sum([r[k]["confusion"] for r in rows], axis=0)
            return round(float(np.trace(cm) / cm.sum()), 4)

        done["summary"] = {
            "places": len(rows),
            "old_pooled_accuracy": pooled("old"),
            "new_pooled_accuracy": pooled("new"),
            "old_mean_seconds": round(
                float(np.mean([r["old"]["download_s"] + r["old"]["classify_s"] for r in rows])), 1
            ),
            "new_mean_seconds": round(
                float(np.mean([r["new"]["download_s"] + r["new"]["classify_s"] for r in rows])), 1
            ),
        }
        path.write_text(json.dumps(done, indent=1))
        print(json.dumps(done["summary"]))
