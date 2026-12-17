"""Night lights fact check: does SatQuery see what the world knows happened?

Each case names a real event reported by news, the World Bank or NASA, and the direction the lights should
move. The script measures it with the same code the app uses (NASA's free daily Black Marble pictures)
and writes results.json next to this file. Run from backend/:  python -m eval.nightlights.factcheck
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from app import nightlights as nl

HERE = Path(__file__).resolve().parent
COUNTRIES = json.loads((HERE.parents[2] / "public" / "data" / "countries.geojson").read_text())


def shape(code: str) -> dict:
    return next(f["geometry"] for f in COUNTRIES["features"] if f["properties"].get("ADM0_A3") == code)


# kind "country": whole country, yearly; "box": a box, yearly; "month": a box, month by month.
# expect: "down" (at least 10 % dimmer), "up" (at least 10 % brighter), "flat" (within ±15 %),
# "blackout" (a month at least 30 % below the months before it).
CASES = [
    {
        "name": "Ukraine, war (2021 → 2023)",
        "kind": "country",
        "code": "UKR",
        "years": (2021, 2023),
        "expect": "down",
        "fact": "Russian strikes on power plants from Oct 2022; large parts of Ukraine dark in winter 2022-23.",
    },
    {
        "name": "Sudan, civil war (2022 → 2024)",
        "kind": "country",
        "code": "SDN",
        "years": (2022, 2024),
        "expect": "down",
        "fact": "War since April 2023; Khartoum's grid and fuel supply collapsed.",
    },
    {
        "name": "Gaza Strip, war (2022 → 2024)",
        "kind": "box",
        "bbox": (34.21, 31.21, 34.57, 31.6),
        "years": (2022, 2024),
        "expect": "down",
        "fact": "Since Oct 2023 the only power plant stopped and Israeli supply lines were cut.",
    },
    {
        "name": "Syria, war (2012 → 2014)",
        "kind": "country",
        "code": "SYR",
        "years": (2012, 2014),
        "expect": "down",
        "fact": "Studies (Li & Li 2014) found Syria lost most of its night lights in 2011-2014.",
    },
    {
        "name": "Venezuela, power crisis (2014 → 2020)",
        "kind": "country",
        "code": "VEN",
        "years": (2014, 2020),
        "expect": "down",
        "fact": "Economic collapse and nationwide blackouts in 2019.",
    },
    {
        "name": "Puerto Rico, Hurricane Maria (2017)",
        "kind": "month",
        "bbox": (-66.3, 18.25, -65.85, 18.5),
        "month_year": 2017,
        "years": (2016, 2017),
        "expect": "blackout",
        "fact": "Maria (20 Sep 2017) cut power to the whole island for months.",
    },
    {
        "name": "Bangladesh, fast growth (2013 → 2023)",
        "kind": "country",
        "code": "BGD",
        "years": (2013, 2023),
        "expect": "up",
        "fact": "Electricity access rose from about 60 % to almost 100 % (World Bank).",
    },
    {
        "name": "India, rural electrification (2013 → 2023)",
        "kind": "country",
        "code": "IND",
        "years": (2013, 2023),
        "expect": "up",
        "fact": "All villages electrified by 2018 (Saubhagya / DDUGJY).",
    },
    {
        "name": "Ethiopia, Addis Ababa growth (2014 → 2024)",
        "kind": "box",
        "bbox": (38.6, 8.85, 38.95, 9.15),
        "years": (2014, 2024),
        "expect": "up",
        "fact": "One of Africa's fastest-growing capitals.",
    },
    {
        "name": "Netherlands, steady rich country (2016 → 2024)",
        "kind": "country",
        "code": "NLD",
        "years": (2016, 2024),
        "expect": "flat",
        "fact": "Fully electrified for decades; slow change only (LED street lights, greenhouses).",
    },
    {
        "name": "Japan, steady rich country (2016 → 2024)",
        "kind": "country",
        "code": "JPN",
        "years": (2016, 2024),
        "expect": "flat",
        "fact": "Fully electrified; population slowly shrinking.",
    },
]


def judge(expect: str, change: float | None, blackouts: list) -> bool:
    if expect == "blackout":
        return bool(blackouts)
    if change is None:
        return False
    return {"down": change <= -10, "up": change >= 10, "flat": abs(change) <= 15}[expect]


def run() -> list[dict]:
    out = []
    for case in CASES:
        t0 = time.time()
        start, end = case["years"]
        if case["kind"] == "country":
            report = nl.analyse_country(shape(case["code"]), case["name"], start, end)
        else:
            report = nl.analyse(case["bbox"], start, end, case.get("month_year"), case["name"])
        monthly = [b for b in report["blackouts"] if " " in b["period"]]  # month labels are "Feb 2021"
        blackouts = monthly if case["expect"] == "blackout" else report["blackouts"]
        row = {
            "name": case["name"],
            "expect": case["expect"],
            "fact": case["fact"],
            "change_pct": report["change_pct"],
            "series": [(s["period"], s["mean"]) for s in report["series"]],
            "monthly": [(s["period"], s["mean"]) for s in report["monthly"]],
            "blackouts": [(b["period"], b["drop_pct"]) for b in blackouts],
            "seconds": round(time.time() - t0, 1),
        }
        row["agrees"] = judge(case["expect"], report["change_pct"], blackouts)
        print(
            json.dumps(
                {k: row[k] for k in ("name", "expect", "change_pct", "blackouts", "agrees", "seconds")}
            ),
            flush=True,
        )
        out.append(row)
    (HERE / "results.json").write_text(json.dumps(out, indent=1))
    print(f"agrees: {sum(r['agrees'] for r in out)} / {len(out)}")
    return out


if __name__ == "__main__":
    run()
