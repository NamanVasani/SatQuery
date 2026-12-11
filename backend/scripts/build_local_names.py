"""Add trusted local-script names to the built-in city and country lists.

Source: GeoNames (https://www.geonames.org/, CC BY 4.0) - cities1000.zip, alternateNamesV2.zip,
countryInfo.txt from https://download.geonames.org/export/dump/. Nothing is translated or invented:
a local name is only added when GeoNames has a name tagged with the place's local language, written
in that language's own (non-Latin) script, that is not marked colloquial or historic.

Local language:
* India: the official language of the state (Gujarat -> Gujarati, Tamil Nadu -> Tamil, ...);
  Hindi for Hindi-belt states and union territories.
* Every other country: the first language GeoNames lists for that country. When it is English, or
  written in Latin letters (French, Spanish, Portuguese...), no local name is added.

Writes "name_local" (and "name_local_lang") into public/data/cities.geojson properties and
"NAME_LOCAL" (and "NAME_LOCAL_LANG") into public/data/countries.geojson. Re-running is safe.

Usage: python backend/scripts/build_local_names.py <folder with the three GeoNames files>
"""

from __future__ import annotations

import csv
import io
import json
import math
import sys
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CITIES = ROOT / "public" / "data" / "cities.geojson"
COUNTRIES = ROOT / "public" / "data" / "countries.geojson"
BACKEND_COPY = ROOT / "backend" / "app" / "local_names.json"  # same names for server-side labels

# Unicode script name (first word of unicodedata.name) each language must be written in.
SCRIPT = {
    "ar": "ARABIC", "ur": "ARABIC", "fa": "ARABIC", "ps": "ARABIC", "sd": "ARABIC", "ug": "ARABIC", "ckb": "ARABIC",
    "hi": "DEVANAGARI", "mr": "DEVANAGARI", "ne": "DEVANAGARI", "sa": "DEVANAGARI", "kok": "DEVANAGARI",
    "gu": "GUJARATI", "bn": "BENGALI", "as": "BENGALI", "ta": "TAMIL", "te": "TELUGU", "kn": "KANNADA",
    "ml": "MALAYALAM", "or": "ORIYA", "pa": "GURMUKHI", "si": "SINHALA", "dv": "THAANA",
    "ru": "CYRILLIC", "uk": "CYRILLIC", "be": "CYRILLIC", "bg": "CYRILLIC", "sr": "CYRILLIC", "mk": "CYRILLIC",
    "kk": "CYRILLIC", "ky": "CYRILLIC", "tg": "CYRILLIC", "mn": "CYRILLIC",
    "zh": "CJK", "ja": "CJK", "ko": "HANGUL", "th": "THAI", "lo": "LAO", "km": "KHMER", "my": "MYANMAR",
    "he": "HEBREW", "yi": "HEBREW", "el": "GREEK", "ka": "GEORGIAN", "hy": "ARMENIAN", "am": "ETHIOPIC",
    "ti": "ETHIOPIC", "bo": "TIBETAN", "dz": "TIBETAN",
}  # fmt: skip
JAPANESE_EXTRA = ("HIRAGANA", "KATAKANA")

# Official language of each Indian state (Natural Earth adm1name spelling). Missing -> Hindi.
INDIA_STATE_LANGUAGE = {
    "Gujarat": "gu", "Maharashtra": "mr", "Tamil Nadu": "ta", "Puducherry": "ta", "Karnataka": "kn",
    "Kerala": "ml", "Andhra Pradesh": "te", "Telangana": "te", "West Bengal": "bn", "Orissa": "or",
    "Odisha": "or", "Punjab": "pa", "Assam": "as", "Jammu and Kashmir": "ur", "Goa": "kok",
    "Dadra and Nagar Haveli": "gu",
}  # fmt: skip


def script_ok(text: str, lang: str) -> bool:
    """True when every letter of text is in the language's own script (spaces/punctuation allowed)."""
    want = SCRIPT.get(lang)
    if not want or not text.strip():
        return False
    letters = [c for c in text if unicodedata.category(c).startswith(("L", "M"))]
    if not letters:
        return False
    for c in letters:
        name = unicodedata.name(c, "")
        if want == "CJK":
            if not (name.startswith("CJK") or (lang == "ja" and name.startswith(JAPANESE_EXTRA))):
                return False
        elif not name.startswith(want):
            return False
    return True


def km(lat1, lon1, lat2, lon2) -> float:
    p = math.pi / 180
    a = 0.5 - math.cos((lat2 - lat1) * p) / 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lon2 - lon1) * p)) / 2
    return 12742 * math.asin(math.sqrt(a))


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold().strip()


def load_countries(folder: Path) -> tuple[dict, dict, dict]:
    """(iso2 -> first language, iso3 -> iso2, iso2 -> geonameid)."""
    lang, iso3, gid = {}, {}, {}
    for line in (folder / "countryInfo.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        cols = line.split("\t")
        langs = [x.split("-")[0] for x in cols[15].split(",") if x]
        lang[cols[0]] = langs[0] if langs else ""
        iso3[cols[1]] = cols[0]
        gid[cols[0]] = cols[16]
    return lang, iso3, gid


def load_cities1000(folder: Path) -> dict:
    """iso2 -> list of (geonameid, name, asciiname, alternates(set), lat, lon, population)."""
    out = defaultdict(list)
    with zipfile.ZipFile(folder / "cities1000.zip") as z, z.open("cities1000.txt") as raw:
        for line in io.TextIOWrapper(raw, encoding="utf-8"):
            c = line.rstrip("\n").split("\t")
            alts = {fold(x) for x in c[3].split(",") if x}
            out[c[8]].append((c[0], fold(c[1]), fold(c[2]), alts, float(c[4]), float(c[5]), int(c[14] or 0)))
    return out


def match_city(props: dict, candidates: list) -> str | None:
    """GeoNames id of the Natural Earth city: same country, a matching name, nearest within 30 km."""
    lat, lon = float(props["latitude"]), float(props["longitude"])
    names = {fold(str(props.get(k) or "")) for k in ("name", "nameascii", "namealt", "meganame", "ls_name")} - {""}
    best = None
    for gid, name, ascii_, alts, clat, clon, pop in candidates:
        d = km(lat, lon, clat, clon)
        if d > 30 or not (names & ({name, ascii_} | alts)):
            continue
        key = (d > 10, -pop, d)  # close matches first, then the biggest place
        if best is None or key < best[0]:
            best = (key, gid)
    return best[1] if best else None


def load_alternates(folder: Path, wanted: dict[str, str]) -> dict[str, str]:
    """geonameid -> best local name in wanted[geonameid]'s language."""
    found: dict[str, tuple] = {}
    with zipfile.ZipFile(folder / "alternateNamesV2.zip") as z, z.open("alternateNamesV2.txt") as raw:
        reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE)
        for row in reader:
            if len(row) < 8 or row[1] not in wanted:
                continue
            gid, lang, name = row[1], row[2], row[3].strip()
            colloquial, historic = row[6] == "1", row[7] == "1"
            if lang != wanted[gid] or colloquial or historic or not script_ok(name, lang):
                continue
            # a plain name before one with a province after a comma, then preferred, then short, then the first one listed
            rank = ("," in name or "،" in name, row[4] != "1", row[5] != "1", int(row[0]))
            if gid not in found or rank < found[gid][0]:
                found[gid] = (rank, name)
    return {gid: name for gid, (_, name) in found.items()}


def main(folder: Path) -> None:
    first_lang, iso3_to_2, country_gid = load_countries(folder)
    cities = json.loads(CITIES.read_text(encoding="utf-8"))
    countries = json.loads(COUNTRIES.read_text(encoding="utf-8"))
    by_country = load_cities1000(folder)

    wanted: dict[str, str] = {}
    city_ids = []
    for feature in cities["features"]:
        p = feature["properties"]
        iso2 = str(p.get("iso_a2") or "")
        lang = INDIA_STATE_LANGUAGE.get(p.get("adm1name"), "hi") if iso2 == "IN" else first_lang.get(iso2, "")
        gid = match_city(p, by_country.get(iso2, [])) if lang in SCRIPT else None
        city_ids.append((gid, lang))
        if gid:
            wanted[gid] = lang
    country_ids = []
    for feature in countries["features"]:
        iso2 = iso3_to_2.get(str(feature["properties"].get("ADM0_A3") or ""), "")
        lang = "hi" if iso2 == "IN" else first_lang.get(iso2, "")
        gid = country_gid.get(iso2) if lang in SCRIPT else None
        country_ids.append((gid, lang))
        if gid:
            wanted[gid] = lang
    names = load_alternates(folder, wanted)

    done_cities = 0
    for feature, (gid, lang) in zip(cities["features"], city_ids):
        p = feature["properties"]
        local = names.get(gid or "", "")
        p.pop("name_local", None), p.pop("name_local_lang", None)
        if local and fold(local) != fold(p["name"]):
            p["name_local"], p["name_local_lang"] = local, lang
            done_cities += 1
    done_countries = 0
    for feature, (gid, lang) in zip(countries["features"], country_ids):
        p = feature["properties"]
        local = names.get(gid or "", "")
        p.pop("NAME_LOCAL", None), p.pop("NAME_LOCAL_LANG", None)
        if local:
            p["NAME_LOCAL"], p["NAME_LOCAL_LANG"] = local, lang
            done_countries += 1
    for data in (cities, countries):
        data["local_names_source"] = "Local-script names: GeoNames (geonames.org), CC BY 4.0"
    CITIES.write_text(json.dumps(cities, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    COUNTRIES.write_text(json.dumps(countries, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    BACKEND_COPY.write_text(
        json.dumps(
            {
                "source": "GeoNames (geonames.org), CC BY 4.0",
                "cities": [
                    [f["properties"]["name"], f["properties"]["adm0name"], round(float(f["properties"]["latitude"]), 4),
                     round(float(f["properties"]["longitude"]), 4), f["properties"]["name_local"]]
                    for f in cities["features"] if f["properties"].get("name_local")
                ],
                "countries": {
                    f["properties"]["NAME"]: f["properties"]["NAME_LOCAL"]
                    for f in countries["features"] if f["properties"].get("NAME_LOCAL")
                },
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )  # fmt: skip
    print(f"cities with a local name: {done_cities} of {len(cities['features'])}")
    print(f"countries with a local name: {done_countries} of {len(countries['features'])}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
