"""Check the keyless building history against true OSM history (Overpass "attic" queries).

For a few small boxes it compares, per year, the free method (buildings on today's map whose id
existed on 1 January) with Overpass retro queries (buildings actually on the map on 1 January).
Slow on purpose (one query at a time, pauses). Writes eval/osm_history/validation.json.

usage (from backend/): python -m eval.osm_history.validate
"""

import json
import time
from pathlib import Path

import httpx

from app.infrastructure import id_limit

URL = "https://overpass-api.de/api/interpreter"
BOXES = {
    "Delhi (दिल्ली)": (77.20, 28.60, 77.23, 28.63),
    "Nairobi": (36.80, -1.30, 36.83, -1.27),
    "Dubai (دبي)": (55.26, 25.18, 55.29, 25.21),
    "Berlin": (13.38, 52.50, 13.41, 52.53),
}
YEARS = (2016, 2020, 2024)


def post(query):
    for attempt in range(4):
        r = httpx.post(
            URL, data={"data": query}, timeout=180, headers={"User-Agent": "SatQuery-AI/0.1 (validation)"}
        )
        if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
            return r.json()["elements"]
        time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"overpass failed {r.status_code}")


def main():
    out = {}
    for name, (w, s, e, n) in BOXES.items():
        box = f"{s},{w},{n},{e}"
        rows = {}
        for year in YEARS:
            attic = post(
                f'[out:json][timeout:170][date:"{year}-01-01T00:00:00Z"];'
                f'(way["building"]["building"!="no"]({box});rel["building"]["building"!="no"]({box}););out count;'
            )
            true_count = int(attic[0]["tags"]["total"])
            time.sleep(5)
            wl, rl = id_limit("way", year), id_limit("relation", year)
            free = post(
                f'[out:json][timeout:170];(way["building"]["building"!="no"]({box})(if:id()<{wl});'
                f'rel["building"]["building"!="no"]({box})(if:id()<{rl}););out count;'
            )
            rows[year] = {"true_osm_history": true_count, "free_method": int(free[0]["tags"]["total"])}
            print(name, year, rows[year], flush=True)
            time.sleep(5)
        a, b = YEARS[0], YEARS[-1]
        growth = lambda k: round((rows[b][k] - rows[a][k]) / max(rows[a][k], 1) * 100, 1)  # noqa: E731
        out[name] = {
            "years": rows,
            "growth_true_pct": growth("true_osm_history"),
            "growth_free_pct": growth("free_method"),
            "mean_abs_count_error_pct": round(
                sum(
                    abs(r["free_method"] - r["true_osm_history"]) / max(r["true_osm_history"], 1)
                    for r in rows.values()
                )
                / len(rows)
                * 100,
                1,
            ),
        }
        Path(__file__).with_name("validation.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
