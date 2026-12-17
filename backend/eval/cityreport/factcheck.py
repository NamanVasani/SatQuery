"""City report fact check (16 Dec 2026): the yearly land map's built-up change against what is known,
and its 2021 level against ESA WorldCover 2021. Run from backend/: python -m eval.cityreport.factcheck"""

import json
from pathlib import Path

import numpy as np

from app import city_report as cr, worldcover as wc

# Box, and what is known (direction of built-up change 2017-2023).
CITIES = {
    "Lagos": ([3.20, 6.40, 3.60, 6.70], "grows fast (Lekki, Ikorodu)", "up"),
    "Dhaka": ([90.30, 23.65, 90.50, 23.90], "one of the fastest-growing megacities", "up"),
    "Delhi": (
        [77.00, 28.50, 77.35, 28.80],
        "core already built; growth is outside this box (Gurugram, Noida)",
        "small",
    ),
    "Dubai": ([55.10, 25.00, 55.45, 25.30], "new districts (Dubai South, MBR City, Dubai Hills)", "up"),
    "Cairo": ([31.15, 29.95, 31.40, 30.15], "dense; slow edge growth", "small"),
    "Paris": ([2.22, 48.80, 2.47, 48.91], "fully built city of Paris, stable", "flat"),
    "Tokyo": ([139.60, 35.60, 139.85, 35.78], "fully built, stable", "flat"),
    "Jakarta": ([106.70, -6.30, 106.95, -6.08], "dense core, stable", "small"),
    "Houston": ([-95.55, 29.65, -95.20, 29.90], "suburban growth at the west edge", "small"),
    "Sao Paulo": ([-46.80, -23.70, -46.50, -23.45], "dense, stable", "small"),
    "Sydney": ([151.00, -33.95, 151.30, -33.75], "stable inner city", "small"),
    "Nairobi": ([36.70, -1.35, 36.95, -1.20], "growing", "up"),
    "Tromso": ([18.90, 69.62, 19.02, 69.70], "small Arctic town, stable", "flat"),
}


def ok(direction: str, change: float) -> bool:
    return {"up": change >= 2, "small": -1 <= change <= 4, "flat": abs(change) <= 1}[direction]


def main():
    out = {}
    src = cr.LandMapSource()
    for name, (bbox, fact, direction) in CITIES.items():
        shape = cr.grid_shape(bbox)
        maps = {y: src.read(bbox, y, shape) for y in (2017, 2021, 2023)}
        valid = np.logical_and.reduce([~np.isin(m, cr.NO_DATA_CODES) for m in maps.values()])
        built = {y: round(float((m[valid] == 7).mean() * 100), 1) for y, m in maps.items()}
        ref = wc.summarise(wc.read_codes(bbox, max(shape)), bbox)["group_fractions"][1] * 100
        change = round(built[2023] - built[2017], 1)
        out[name] = {
            "fact": fact,
            "expected": direction,
            "built_2017": built[2017],
            "built_2021": built[2021],
            "built_2023": built[2023],
            "change_2017_2023": change,
            "worldcover_2021": round(ref, 1),
            "gap_vs_worldcover_2021": round(built[2021] - ref, 1),
            "matches": ok(direction, change),
        }
        print(name, out[name], flush=True)
    Path(__file__).with_name("results.json").write_text(json.dumps(out, indent=1))
    print("matches", sum(v["matches"] for v in out.values()), "/", len(out))


if __name__ == "__main__":
    main()
