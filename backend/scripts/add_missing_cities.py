"""Add big cities (1 million people or more) that the built-in city list is missing.

The built-in list (public/data/cities.geojson) is Natural Earth's small populated-places file, which
leaves out big cities such as Rotterdam, Yokohama, Howrah and Sharjah. Without them an area near the
Port of Rotterdam was described as "19 km from The Hague".

Source: Natural Earth 10m populated places (public domain),
https://naciscdn.org/naturalearth/10m/cultural/ne_10m_populated_places.zip - unzip it and pass the
.dbf path. Local-script names come only from Natural Earth's own NAME_xx fields, in the same local
language the rest of the list uses for that country (Indian states: the state's official language).
A city whose country needs a local-script name that Natural Earth does not have is skipped, never
added with an English-only name. Re-running is safe. Also refreshes backend/app/local_names.json.

Usage: python backend/scripts/add_missing_cities.py <path to ne_10m_populated_places.dbf>
"""

from __future__ import annotations

import json
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_local_names import INDIA_STATE_LANGUAGE, script_ok  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CITIES = ROOT / "public" / "data" / "cities.geojson"
BACKEND_COPY = ROOT / "backend" / "app" / "local_names.json"
MIN_POPULATION = 1_000_000
# Local language -> Natural Earth field holding that language's name.
NE_FIELD = {
    "zh": "NAME_ZH", "ja": "NAME_JA", "ko": "NAME_KO", "ar": "NAME_AR", "fa": "NAME_FA", "he": "NAME_HE",
    "ru": "NAME_RU", "uk": "NAME_UK", "ur": "NAME_UR", "bn": "NAME_BN", "hi": "NAME_HI", "el": "NAME_EL",
}  # fmt: skip


def read_dbf(path: Path) -> list[dict]:
    """Minimal dBASE reader (Natural Earth files are plain dBASE III)."""
    data = path.read_bytes()
    count, header_len, record_len = struct.unpack("<IHH", data[4:12])
    fields, offset = [], 32
    while data[offset] != 0x0D:
        raw = data[offset : offset + 32]
        fields.append((raw[:11].split(b"\0")[0].decode(), chr(raw[11]), raw[16]))
        offset += 32
    rows = []
    for index in range(count):
        record = data[header_len + index * record_len : header_len + (index + 1) * record_len]
        position, row = 1, {}
        for name, kind, length in fields:
            value = record[position : position + length].decode("utf-8", "replace").strip()
            position += length
            if kind in "NF":
                try:
                    value = float(value) if "." in value else int(value)
                except ValueError:
                    value = None
            row[name] = value
        rows.append(row)
    return rows


def local_language(row: dict, country_language: dict[str, str]) -> str | None:
    if row["ADM0_A3"] == "IND":
        return INDIA_STATE_LANGUAGE.get(row["ADM1NAME"], "hi")
    return country_language.get(row["ADM0_A3"])


def main(dbf: Path) -> None:
    cities = json.loads(CITIES.read_text(encoding="utf-8"))
    features = cities["features"]
    have_ids = {f["properties"]["ne_id"] for f in features if f["properties"].get("ne_id")}
    have_names = {(f["properties"]["name"], f["properties"].get("adm0_a3")) for f in features}
    # Countries whose cities carry local-script names, and in which language (most common one).
    by_country: dict[str, Counter] = {}
    for f in features:
        p = f["properties"]
        if p.get("name_local_lang") and p.get("adm0_a3") != "IND":
            by_country.setdefault(p["adm0_a3"], Counter())[p["name_local_lang"]] += 1
    country_language = {code: counts.most_common(1)[0][0] for code, counts in by_country.items()}
    added, skipped = [], []
    for row in read_dbf(dbf):
        if not row.get("POP_MAX") or row["POP_MAX"] < MIN_POPULATION:
            continue
        if row.get("NE_ID") in have_ids or (row["NAME"], row["ADM0_A3"]) in have_names:
            continue
        props = {
            "scalerank": row.get("SCALERANK"), "featurecla": row.get("FEATURECLA"), "name": row["NAME"],
            "nameascii": row.get("NAMEASCII"), "adm1name": row.get("ADM1NAME"), "adm0name": row.get("ADM0NAME"),
            "sov0name": row.get("SOV0NAME"), "adm0_a3": row["ADM0_A3"], "iso_a2": row.get("ISO_A2"),
            "latitude": row["LATITUDE"], "longitude": row["LONGITUDE"], "pop_max": row["POP_MAX"],
            "pop_min": row.get("POP_MIN"), "min_zoom": row.get("MIN_ZOOM"), "ne_id": row.get("NE_ID"),
        }  # fmt: skip
        lang = local_language(row, country_language)
        if lang:
            field = "NAME_ZHT" if row["ADM0_A3"] == "TWN" and lang == "zh" else NE_FIELD.get(lang)
            local = (row.get(field) or "").strip() if field else ""
            if not local or not script_ok(local, lang):
                skipped.append(f"{row['NAME']} ({row['ADM0_A3']}, needs {lang})")
                continue
            props["name_local"], props["name_local_lang"] = local, lang
        features.append(
            {
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "Point", "coordinates": [row["LONGITUDE"], row["LATITUDE"]]},
            }
        )
        have_names.add((row["NAME"], row["ADM0_A3"]))
        added.append(f"{row['NAME']} ({row['ADM0_A3']})")
    CITIES.write_text(json.dumps(cities, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    backend = json.loads(BACKEND_COPY.read_text(encoding="utf-8"))
    known = {(c[0], c[1]) for c in backend["cities"]}
    for f in features:
        p = f["properties"]
        if p.get("name_local") and (p["name"], p["adm0name"]) not in known:
            backend["cities"].append(
                [p["name"], p["adm0name"], round(float(p["latitude"]), 4), round(float(p["longitude"]), 4), p["name_local"]]
            )
    BACKEND_COPY.write_text(json.dumps(backend, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Added {len(added)} cities: {', '.join(added)}")
    print(f"Skipped {len(skipped)} (no trusted local-script name): {', '.join(skipped)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
