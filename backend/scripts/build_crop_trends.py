"""Yearly national crop area and production (FAOSTAT) for the crop map's trend chart.

Source: FAOSTAT "Crops and livestock products" bulk file (FAO, CC BY 4.0),
https://bulks-faostat.fao.org/production/Production_Crops_Livestock_E_All_Data_(Normalized).zip
Country codes: FAO M49 numbers matched to ISO3 with GeoNames countryInfo.txt (CC BY 4.0).

Only real reported/estimated FAO values are kept (no gap filling, no smoothing). Writes
backend/app/crop_atlas_data/trends.json.

Usage: python backend/scripts/build_crop_trends.py <FAOSTAT normalized csv> <countryInfo.txt>
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app" / "crop_atlas_data" / "trends.json"
FIRST_YEAR = 2000

# Crop map key -> FAOSTAT item codes (summed when more than one).
ITEMS = {
    "rice": [27], "wheat": [15], "maize": [56], "bajra_millets": [79], "jowar": [83], "barley": [44],
    "sugarcane": [156], "cotton": [328], "jute": [780], "mustard": [270], "soybean": [236], "groundnut": [242],
    "sunflower": [267], "sesame": [289], "chana": [191], "tur": [197], "moong_urad": [176], "lentil": [201],
    "potato": [116], "onion": [403], "tomato": [388], "tea": [667], "coffee": [656], "rubber": [836],
    "coconut": [249], "banana": [486], "mango": [571], "citrus": [1804], "tobacco": [826], "cassava": [125],
    "cocoa": [661], "oil_palm": [254],
}  # fmt: skip
ITEM_NAMES = {
    27: "Rice", 15: "Wheat", 56: "Maize (corn)", 79: "Millet", 83: "Sorghum", 44: "Barley", 156: "Sugar cane",
    328: "Seed cotton, unginned", 780: "Jute, raw or retted", 270: "Rape or colza seed", 236: "Soya beans",
    242: "Groundnuts, excluding shelled", 267: "Sunflower seed", 289: "Sesame seed", 191: "Chick peas, dry",
    197: "Pigeon peas, dry", 176: "Beans, dry", 201: "Lentils, dry", 116: "Potatoes",
    403: "Onions and shallots, dry", 388: "Tomatoes", 667: "Tea leaves", 656: "Coffee, green",
    836: "Natural rubber in primary forms", 249: "Coconuts, in shell", 486: "Bananas",
    571: "Mangoes, guavas and mangosteens", 1804: "Citrus Fruit, Total", 826: "Unmanufactured tobacco",
    125: "Cassava, fresh", 661: "Cocoa beans", 254: "Oil palm fruit",
}  # fmt: skip
AREA, PRODUCTION = "5312", "5510"


def m49_to_iso3(country_info: Path) -> dict[str, str]:
    out = {}
    for line in country_info.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        cols = line.split("\t")
        out[str(int(cols[2]))] = cols[1]
    return out


def main(csv_path: Path, country_info: Path) -> None:
    iso = m49_to_iso3(country_info)
    wanted = {code: key for key, codes in ITEMS.items() for code in codes}
    # values[crop][iso3][year] = [area_ha, production_t]
    values: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: [None, None])))
    last_year = FIRST_YEAR
    with csv_path.open(encoding="latin-1", newline="") as handle:
        for row in csv.DictReader(handle):
            item = int(row["Item Code"])
            if item not in wanted or row["Element Code"] not in (AREA, PRODUCTION):
                continue
            if int(row["Area Code"]) >= 5000:  # FAO regional aggregates
                continue
            m49 = row["Area Code (M49)"].lstrip("'")
            code = iso.get(str(int(m49))) if m49.isdigit() else None
            year = int(row["Year"])
            if not code or year < FIRST_YEAR or row["Value"] in ("", None):
                continue
            slot = values[wanted[item]][code][year]
            index = 0 if row["Element Code"] == AREA else 1
            slot[index] = (slot[index] or 0) + float(row["Value"])
            last_year = max(last_year, year)
    years = list(range(FIRST_YEAR, last_year + 1))
    data = {}
    for crop, countries in values.items():
        data[crop] = {}
        for code, by_year in countries.items():
            area = [None if by_year.get(y, [None])[0] is None else round(by_year[y][0]) for y in years]
            prod = [None if by_year.get(y, [None, None])[1] is None else round(by_year[y][1]) for y in years]
            if any(a for a in area) or any(p for p in prod):
                data[crop][code] = [area, prod]
    OUT.write_text(
        json.dumps(
            {
                "source": "FAOSTAT, Crops and livestock products (FAO), CC BY 4.0",
                "url": "https://www.fao.org/faostat/en/#data/QCL",
                "years": years,
                "items": {key: [ITEM_NAMES[c] for c in codes] for key, codes in ITEMS.items()},
                "data": data,
            },
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    print(f"years {years[0]}-{years[-1]}, crops {len(data)}, country series {sum(len(v) for v in data.values())}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
