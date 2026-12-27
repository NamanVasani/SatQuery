"""Ask SatQuery: turn a plain-English (or Hinglish, or misspelt) question into one of the improved modules.

Rules, not a language model: they are fast (well under a second), give the same answer every time and work
on the online Space without Ollama. Every answer says what will be run, for which place and dates, and is
honest when a question cannot be answered from satellite pictures (the future, counting cars, water safety).

Place names are found in the question and looked up worldwide (OpenStreetMap, English names). Only the
place words are sent to the place search, never the whole question.
"""

from __future__ import annotations

import difflib
import json
import re
from datetime import date
from functools import lru_cache
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import crop_atlas, light_server
from .country_check import _inside_ring, _polygons
from .geocode import search_place

router = APIRouter()

Route = Literal[
    "flood_now",
    "flood_risk",
    "monsoon",
    "farm",
    "crop_type",
    "crop_atlas",
    "landcover",
    "current",
    "change",
    "sar",
    "night_lights",
    "city_report",
    "places",
]

# The page (tab key, see lib/routes.ts) that answers each route, and how it is named to the person.
PAGES: dict[str, tuple[str, str]] = {
    "flood_now": ("/flood", "Floods › Flooded now"),
    "flood_risk": ("/flood-risk", "Floods › Flood risk"),
    "monsoon": ("/monsoon", "Floods › Rainy season"),
    "farm": ("/farm", "Farms & crops › Field health"),
    "crop_type": ("/crop-type", "Farms & crops › Which crop"),
    "crop_atlas": ("/crop-atlas", "Farms & crops › Where a crop grows"),
    "landcover": ("/landcover", "Land & change › What the land is"),
    "current": ("/analysis", "Land & change › Greenness today"),
    "change": ("/change", "Land & change › Before / after"),
    "sar": ("/radar", "Floods › Radar measurements"),
    "night_lights": ("/night-lights", "Night lights"),
    "city_report": ("/city-report", "City report"),
    "places": ("/planet", "Ask SatQuery › Many places"),
}

# Hinglish and common short forms -> English words the rules below understand.
SYNONYMS = {
    "baadh": "flood",
    "badh": "flood",
    "baad": "flood",
    "baarh": "flood",
    "barh": "flood",
    "sailaab": "flood",
    "selab": "flood",
    "sailab": "flood",
    "baarish": "rain",
    "barish": "rain",
    "barsaat": "rain",
    "barsat": "rain",
    "hariyali": "greenery",
    "hariyaali": "greenery",
    "hara": "green",
    "hari": "green",
    "fasal": "crop",
    "fasl": "crop",
    "fasalein": "crops",
    "kheti": "farming",
    "khet": "field",
    "kheton": "fields",
    "raat": "night",
    "roshni": "lights",
    "bijli": "electricity",
    "shehar": "city",
    "sheher": "city",
    "shahar": "city",
    "paani": "water",
    "pani": "water",
    "jungle": "forest",
    "jangal": "forest",
    "nadi": "river",
    "abhi": "now",
    "aaj": "today",
    "kitni": "how much",
    "kitna": "how much",
    "kaisa": "how",
    "kaise": "how",
    "kahan": "where",
    "kaha": "where",
    "kaun": "which",
    "kaunsi": "which",
    "konsi": "which",
    "kab": "when",
    "zameen": "land",
    "jamin": "land",
    "zamin": "land",
    "imaratein": "buildings",
    "ugta": "grows",
    "ugti": "grows",
    "ugaya": "grown",
    "rite": "right",
    "ryt": "right",
    "ther": "there",
    "thr": "there",
    "hw": "how",
    "wat": "what",
    "wht": "what",
    "wher": "where",
    "abt": "about",
    "plz": "please",
    "nw": "now",
    "tdy": "today",
    "u": "you",
    "r": "are",
    "veg": "vegetation",
    "nite": "night",
    "rn": "now",
    "pls": "please",
}
# Hinglish filler words: never a place name.
FILLER = {
    "kya",
    "hai",
    "hain",
    "mein",
    "me",
    "main",
    "ka",
    "ki",
    "ke",
    "ko",
    "se",
    "aur",
    "ya",
    "tha",
    "thi",
    "hoga",
    "hogi",
    "raha",
    "rahi",
    "rahe",
    "aayi",
    "aaya",
    "ayi",
    "aya",
    "gaya",
    "gayi",
    "par",
    "pe",
    "bhi",
    "batao",
    "bataiye",
    "dikhao",
    "hua",
    "hui",
    "wala",
    "wali",
    "yahan",
    "yaha",
    "is",
    "iss",
    "us",
    "uss",
}
# Words the typo fixer may correct to (topic words only; place names are left alone).
VOCAB = sorted(
    {
        "flood",
        "flooded",
        "flooding",
        "floods",
        "risk",
        "rainy",
        "season",
        "monsoon",
        "crop",
        "crops",
        "farm",
        "farms",
        "farmland",
        "field",
        "fields",
        "healthy",
        "health",
        "vegetation",
        "greenery",
        "green",
        "greener",
        "forest",
        "forests",
        "trees",
        "water",
        "lake",
        "river",
        "night",
        "lights",
        "bright",
        "brightness",
        "dark",
        "darker",
        "electricity",
        "blackout",
        "city",
        "cities",
        "urban",
        "built",
        "buildings",
        "growth",
        "grown",
        "change",
        "changed",
        "compare",
        "between",
        "since",
        "radar",
        "satellite",
        "land",
        "cover",
        "wetland",
        "wetlands",
        "drought",
        "rice",
        "wheat",
        "maize",
        "cotton",
        "sugarcane",
        "soybean",
        "coffee",
        "growing",
        "deforestation",
        "expanding",
        "shrink",
        "shrinking",
        "likely",
        "chance",
        "danger",
        "prone",
        "rain",
        "rainfall",
        "underwater",
        "inundated",
        "today",
        "currently",
        "right",
        "biggest",
        "largest",
    }
)

INDEX_CUES = {
    "ndvi": r"\b(ndvi|vegetat\w*|green\w*|plants?|forests?|trees?|canopy|deforest\w*|woodland|jungle)\b",
    "ndwi": r"\b(ndwi|water|lakes?|rivers?|reservoirs?|wetlands?|seas?|dams?|ponds?)\b",
    "ndbi": r"\b(ndbi|urban\w*|built[ -]?up|buildings?|construct\w*|concrete|sprawl)\b",
}

CONTINENTS = {
    "africa",
    "asia",
    "europe",
    "south america",
    "north america",
    "antarctica",
    "oceania",
    "australia continent",
    "the world",
    "world",
    "earth",
    "the earth",
    "planet",
    "whole world",
    "globe",
}


class AreaIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    bbox: list[float] = Field(min_length=4, max_length=4)
    label: str = Field(default="", max_length=200)
    country: str = Field(default="", max_length=3)


class AskIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)
    area: Optional[AreaIn] = None


class PlaceOut(BaseModel):
    label: str
    name: str
    kind: str
    center: list[float]
    bbox: list[float]
    country: str = ""
    country_name: str = ""
    from_question: bool = True


class AskOut(BaseModel):
    route: Route
    page: str
    page_title: str
    summary: str
    place: Optional[PlaceOut] = None
    index: Optional[Literal["ndvi", "ndwi", "ndbi"]] = None
    before_year: Optional[int] = None
    after_year: Optional[int] = None
    crop: Optional[str] = None
    notes: list[str] = []


class CannotAnswer(Exception):
    pass


# Ordinary English words that look like topic words ("what" ~ "wheat", "sinking" ~ "shrinking"): never "fixed".
COMMON = {
    "what",
    "when",
    "where",
    "which",
    "while",
    "with",
    "will",
    "would",
    "this",
    "that",
    "than",
    "then",
    "there",
    "their",
    "they",
    "them",
    "these",
    "those",
    "have",
    "here",
    "into",
    "over",
    "under",
    "show",
    "tell",
    "much",
    "many",
    "more",
    "most",
    "less",
    "least",
    "sinking",
    "thinking",
    "fold",
    "food",
    "good",
    "wood",
    "woods",
    "fresh",
    "cover",
    "coast",
    "count",
    "court",
    "change",
    "charge",
    "chance",
    "dance",
    "light",
    "right",
    "night",
    "might",
    "fight",
    "sight",
    "tight",
    "weight",
    "height",
    "brought",
    "bright",
    "right",
    "rice",
    "price",
    "nice",
    "race",
    "place",
    "space",
    "face",
    "field",
    "yield",
    "fields",
    "yields",
    "farm",
    "form",
    "firm",
    "from",
    "frame",
    "risk",
    "disk",
    "river",
    "rivers",
    "driver",
    "drivers",
    "liver",
    "lake",
    "like",
    "make",
    "take",
    "sake",
    "green",
    "grown",
    "grow",
    "grows",
    "crown",
    "brown",
    "drown",
    "town",
    "towns",
    "down",
    "data",
    "date",
    "dates",
    "city",
    "cities",
    "built",
    "build",
    "guilt",
    "trees",
    "three",
    "there",
    "lights",
    "flight",
    "flights",
    "floor",
    "flow",
    "flows",
    "dark",
    "park",
    "mark",
    "bark",
    "rain",
    "train",
    "brain",
    "main",
    "again",
    "plain",
    "plains",
    "dry",
    "drier",
    "season",
    "reason",
    "reasons",
    "health",
    "wealth",
    "state",
    "states",
    "water",
    "later",
    "after",
    "today",
    "toda",
    "crops",
    "drops",
    "props",
    "corn",
    "born",
    "worn",
    "torn",
    "horn",
    "growth",
}


def _fix_word(word: str) -> str:
    if word in SYNONYMS:
        return SYNONYMS[word]
    if len(word) < 4 or word in VOCAB or word in COMMON or not word.isalpha():
        return word
    close = [c for c in difflib.get_close_matches(word, VOCAB, n=3, cutoff=0.8) if c[0] == word[0]]
    return close[0] if close else word


def normalise(question: str) -> str:
    """Lower case, Hinglish -> English, small spelling mistakes fixed ("flod" -> "flood")."""
    words = re.findall(r"[\w'-]+|[^\w\s]", question.casefold())
    return " ".join(_fix_word(w) for w in words)


def years_in(text: str) -> list[int]:
    return sorted({int(y) for y in re.findall(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)", text)})


def _has(text: str, pattern: str) -> bool:
    return re.search(pattern, text) is not None


FLOOD = r"\b(flood\w*|inundat\w*|under ?water|submerged|waterlogg\w*|deluge)\b"


@lru_cache(maxsize=1)
def crop_names() -> dict[str, str]:
    """Words -> crop key from the crop atlas list (rice, corn, peanut, ...)."""
    try:
        crops = crop_atlas.crop_list()
    except Exception:  # noqa: BLE001 - atlas data missing: fall back to the common names below
        crops = []
    names = {
        "rice": "rice",
        "paddy": "rice",
        "wheat": "wheat",
        "maize": "maize",
        "corn": "maize",
        "cotton": "cotton",
        "sugarcane": "sugarcane",
        "soybean": "soybean",
        "soybeans": "soybean",
        "soya": "soybean",
        "coffee": "coffee",
        "tea": "tea",
        "cocoa": "cocoa",
        "barley": "barley",
        "potato": "potato",
        "potatoes": "potato",
        "millet": "bajra_millets",
        "millets": "bajra_millets",
        "bajra": "bajra_millets",
        "sorghum": "jowar",
        "jowar": "jowar",
        "mustard": "mustard",
        "canola": "mustard",
        "rapeseed": "mustard",
        "groundnut": "groundnut",
        "peanut": "groundnut",
        "peanuts": "groundnut",
        "sunflower": "sunflower",
        "banana": "banana",
        "bananas": "banana",
        "cassava": "cassava",
        "oil palm": "oil_palm",
        "palm oil": "oil_palm",
        "rubber": "rubber",
        "grapes": "grape",
        "grape": "grape",
        "olive": "olive",
        "olives": "olive",
        "apple": "apple",
        "apples": "apple",
        "oats": "oats",
        "rye": "rye",
        "jute": "jute",
        "tobacco": "tobacco",
        "coconut": "coconut",
        "mango": "mango",
        "mangoes": "mango",
        "onion": "onion",
        "tomato": "tomato",
        "chickpea": "chana",
        "lentil": "lentil",
        "lentils": "lentil",
        "sugar beet": "sugar_beet",
        "sweet potato": "sweet_potato",
        "yam": "yam",
        "sesame": "sesame",
        "citrus": "citrus",
        "orange": "citrus",
        "oranges": "citrus",
    }
    for crop in crops:
        key = crop.get("key")
        if key:
            names.setdefault(str(key).replace("_", " "), key)
    return names


def crop_in(text: str) -> str | None:
    for name in sorted(crop_names(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}\b", text):
            return crop_names()[name]
    return None


def cannot(text: str, raw: str) -> str | None:
    """An honest 'this cannot be answered from satellite pictures' message, or None."""
    this_year = date.today().year
    future_years = [y for y in years_in(text) if y > this_year]
    if future_years:
        return (
            f"Satellites can only show what has already happened, so nobody can show {future_years[0]}. "
            "Try “How has this city grown since 2017?” or “What is the flood risk here?” instead."
        )
    rules = (
        (
            r"\b(drink\w*|potab\w*|safe to swim|toxic\w*|contamin\w*|water quality|pollut\w*|air quality|smog)\b",
            "Satellite pictures here cannot tell if water or air is clean or safe. Ask a local health or water authority. "
            "SatQuery can show where water is and how it changed.",
        ),
        (
            r"\b(how many|number of|count\w*)\b.*\b(cars?|people|persons?|vehicles?|houses?|buildings?|trees?|cows?|animals?|ships?)\b"
            r"|\b(population|how many people)\b",
            "SatQuery cannot count cars, people, houses or trees one by one: the free satellite pictures are 10 m per "
            "pixel. It can measure how much of an area is built-up, green or water.",
        ),
        (
            r"\b(sinking|subsid\w*|earthquakes?|landslides?|volcan\w*|tsunami\w*|wildfires?|burn\w*|fires?)\b",
            "This is not measured by SatQuery yet (sinking ground, earthquakes, landslides, volcanoes and fires need "
            "other satellite methods). It can check floods, crops, land cover, greenery, night lights and city growth.",
        ),
        (
            r"\b(weather|forecast\w*|temperature tomorrow|will it rain|(rain\w*|sunny|cloudy|snow\w*|storm\w*) (today|tonight|tomorrow|next week))\b",
            "SatQuery does not forecast the weather. For forecasts use your national weather service. It can show past "
            "floods, flood risk and rainy-season floods.",
        ),
        (
            r"\b(depth|how deep|height|how tall|volume|price|cost|value of|who (owns|lives)|address of|phone)\b",
            "Satellite pictures here cannot measure depth, height, prices or who owns or lives somewhere.",
        ),
        (
            r"\b(ignore (all|previous|the)|system prompt|jailbreak)\b",
            "SatQuery only answers questions about places on Earth, like “Is Dhaka flooded right now?”.",
        ),
    )
    for pattern, message in rules:
        if re.search(pattern, text):
            return message
    letters = [c for c in raw if c.isalpha()]
    if letters and sum(1 for c in letters if c.isascii()) < len(letters) / 2:
        return (
            "Please ask in English (or Hinglish in Latin letters), for example “Is Patna flooded right now?” or "
            "“Mumbai mein hariyali kitni hai?”."
        )
    return None


def pick_route(text: str) -> tuple[str, list[str]]:
    """Which module answers this (already normalised) question, plus honest notes about it."""
    notes: list[str] = []
    years = years_in(text)
    future = _has(
        text,
        r"\b(will|future|next (week|month|year|monsoon|season)|tomorrow|going to|predict\w*|forecast\w*)\b",
    )
    if _has(
        text,
        r"\b(which|top|rank\w*|list)\b.{0,40}\b(\d+|ten|five|three|biggest|largest|most|least|cities|countries|states|places)\b.{0,60}\b(most|least|lost|gained|greenest|brightest|more|less|cities|places)\b",
    ):
        return "places", notes
    if _has(
        text,
        r"\b(night|nighttime|lights?|bright\w*|dark\w*|electricity|blackouts?|power ?cuts?|power outage\w*)\b",
    ) and not _has(text, r"\b(green\w*|vegetat\w*|flood\w*)\b"):
        return "night_lights", notes
    if (
        _has(text, FLOOD)
        or _has(text, r"\b(rain|rainy|monsoon|rainfall)\b")
        and _has(text, r"\b(water|flood\w*|season)\b")
    ):
        if _has(text, r"\b(rainy|monsoon|rain|rainfall|wet season|every year|each year|seasonal|season)\b"):
            return "monsoon", notes
        if future or _has(
            text,
            r"\b(risk\w*|likely|likelihood|chance|prone|danger\w*|safe|vulnerab\w*|probab\w*|hazard\w*|exposed)\b",
        ):
            if future:
                notes.append(
                    "Nobody can say if a place will flood in a given year. This shows how likely flooding "
                    "is in a big flood year, learnt from past floods."
                )
            return "flood_risk", notes
        if _has(text, r"\b(radar|sar|backscatter|sentinel-?1)\b"):
            return "sar", notes
        if len(years) >= 1 and not _has(
            text, r"\b(now|today|currently|right now|latest|this week|recent\w*)\b"
        ):
            notes.append(
                "“Flooded now” checks the newest radar pictures. Past flood years are in Floods › Rainy season."
            )
        return "flood_now", notes
    if _has(text, r"\b(radar|sar|backscatter|sentinel-?1|ships?|boats?|oil spill|oil slick)\b"):
        return "sar", notes
    crop = crop_in(text)
    if _has(
        text,
        r"\b(where|which (areas|regions|states|districts|parts))\b.{0,60}\b(grow\w*|grown|cultivat\w*|produc\w*|farmed|planted)\b",
    ) or (crop and _has(text, r"\b(grow\w*|grown|cultivat\w*|produc\w*)\b") and _has(text, r"\bwhere\b")):
        return "crop_atlas", notes
    if _has(
        text,
        r"\b(which|what|kind of|type of)\b.{0,20}\b(crops?|growing|grown|planted|grows)\b|\bcrop type\b|\bwhat is (growing|planted)\b",
    ):
        return "crop_type", notes
    if _has(text, r"\b(farm\w*|fields?|crops?|agricultur\w*|harvest\w*|orchards?|plantations?)\b") and _has(
        text, r"\b(health\w*|stress\w*|condition|doing|drought|dry|sick|growing well|good|bad|state)\b"
    ):
        return "farm", notes
    if (
        _has(text, r"\b(city report|grow(n|th)?|expan\w*|sprawl\w*|develop\w*|urbani[sz]\w*)\b")
        and not _has(text, r"\b(green\w*|vegetat\w*|forests?|trees?|water|crops?)\b")
        or (
            _has(text, r"\bcompare\b")
            and len(years) == 2
            and not any(_has(text, c) for c in INDEX_CUES.values())
        )
    ):
        return "city_report", notes
    if _has(
        text,
        r"\b(land ?cover|land ?use|what is the land|land made|made of|what (is|'s) (there|here|on the ground)|"
        r"tell me about|overview|describe|what does .* look like|what kind of land|map of)\b",
    ):
        return "landcover", notes
    index_hits = [k for k, p in INDEX_CUES.items() if _has(text, p)]
    if _has(text, r"\b(farm\w*|crops?|fields?|agricultur\w*)\b") and not index_hits:
        return "farm", notes
    if not index_hits:
        if _has(text, r"\b(chang\w*|compar\w*|grow\w*|grew|since|over the years|over time)\b"):
            return "city_report", notes
        return "", notes
    change = (
        len(years) >= 1
        and _has(
            text,
            r"\b(since|than|compar\w*|chang\w*|between|from|vs|versus|before|after|lost|gain\w*|shrink\w*|shrank|grew|increas\w*|decreas\w*)\b",
        )
        or len(years) == 2
        or _has(
            text,
            r"\b(chang\w*|shrink\w*|shrank|lost|loss|gain\w*|deforest\w*|disappear\w*|increas\w*|decreas\w*|over the years|over time|trend)\b",
        )
    )
    return ("change" if change else "current"), notes


STOP_FOR_PLACE = re.compile(
    r"\b(?:right now|this (?:season|week|year|month)|these days|at night|in (?:19|20)\d{2}|since|between|from|after|before|"
    r"compared?|vs|versus|than|with|using|by|during|over|last|next|now|today|currently|and|or)\b|[?.!,;:]|(?:19|20)\d{2}"
)
TOPIC_WORDS = re.compile(
    r"\b(the|a|an|my|our|this|that|area|region|place|fields?|farms?|farmland|cropland|crops?|city|town|village|district|"
    r"state|country|wetlands?|delta|rainforest|forests?|lakes?|rivers?|coast|outskirts|suburbs|centre|center|parts?|"
    r"surroundings|around|near|in|at|of|for|across|all)\b"
)
# Words that are part of many place names ("Lake Chad", "Nile Delta", "Amazon Rainforest") and are kept.
NAME_PARTS = {
    "lake",
    "river",
    "delta",
    "forest",
    "rainforest",
    "valley",
    "bay",
    "gulf",
    "island",
    "islands",
    "coast",
    "mountains",
    "desert",
    "sea",
    "falls",
    "national",
    "park",
    "basin",
    "plateau",
    "wetlands",
}
# Topic words that are never part of the place ("built-up", "greenery", "nighttime").
TOPIC_TOKENS = (
    r"built[ -]?up\w*",
    r"green\w*",
    r"vegetat\w*",
    r"urban\w*",
    r"flood\w*",
    r"night\w*",
    r"crops?",
    r"farm\w*",
    r"health\w*",
    r"risk\w*",
    r"bright\w*",
    r"dark\w*",
    r"lights?",
    r"water\w*",
    r"grow\w*",
    r"chang\w*",
    r"shrink\w*",
    r"rainy",
    r"monsoon",
    r"seasons?",
    r"radar",
    r"sar",
    r"land",
    r"cover",
    r"forests?",
    r"trees?",
    r"rice|wheat|maize|corn|cotton|coffee|tea|soybeans?|sugarcane",
)
GENERIC_PLACES = {
    "this",
    "here",
    "this area",
    "this field",
    "this place",
    "my field",
    "my farm",
    "the area",
    "there",
    "this region",
    "my area",
    "it",
    "",
}


NOT_PLACE = {
    "is",
    "are",
    "was",
    "were",
    "how",
    "what",
    "which",
    "where",
    "when",
    "why",
    "does",
    "did",
    "do",
    "has",
    "have",
    "had",
    "show",
    "check",
    "tell",
    "me",
    "about",
    "compare",
    "will",
    "can",
    "could",
    "there",
    "any",
    "much",
    "many",
    "flood",
    "risk",
    "green",
    "i",
    "you",
    "please",
    "look",
    "like",
    "get",
    "find",
    "they",
    "still",
    "left",
    "got",
    "get",
    "into",
    "up",
    "it",
    "its",
    "we",
    "who",
    "grow",
    "grown",
    "growing",
    "report",
}


def _place_word(w: str) -> bool:
    low = w.casefold()
    return (
        low not in FILLER
        and normalise(w) not in VOCAB
        and low not in NOT_PLACE
        and not any(re.fullmatch(p, low) for p in TOPIC_TOKENS)
    )


def place_phrase(raw: str) -> str:
    """The place words of a question, keeping "City in Country" together ("Brasília in Brazil")."""
    phrase = _place_phrase(raw)
    if not phrase:
        return phrase
    text = " ".join(raw.replace("’", "'").split())
    # "How green is Brasília in Brazil?" took only the last "in X" (Brazil) and measured a sample box
    # in the middle of the country (live, 22 Dec). A capitalised place right before "in <phrase>" is the real place.
    m = re.search(
        r"((?:[A-Z][\w'.-]*)(?:[ -][A-Z][\w'.-]*)*),?\s+in\s+(?:the\s+)?" + re.escape(phrase) + r"\b", text
    )
    if m:
        words = m.group(1).split()
        while words and not _place_word(words[0]):
            words = words[1:]  # "Is Lagos in Nigeria": drop the question word
        if words and all(_place_word(w) or w.casefold() in NAME_PARTS for w in words):
            return f"{' '.join(words)}, {phrase}"
    return phrase


def _place_phrase(raw: str) -> str:
    """The place words of a question: after in/near/around/of/at, or the capitalised words (English or Hinglish)."""
    text = " ".join(raw.replace("’", "'").split())
    m = re.search(r"\b(?:in|near|around|of|at|for|across|over|outside|inside|within)\s+(.+)", text, re.I)
    candidates = []
    if m:
        tail = m.group(1)
        # Take the last "in X" when several appear ("rice grown in fields in Vietnam").
        for later in re.finditer(r"\b(?:in|near|around|of|at|for|across|outside|inside)\s+(.+)", tail, re.I):
            tail = later.group(1)
        candidates.append(tail)
    caps = re.findall(
        r"(?:[A-Z][\w'’.-]*(?:[ -](?:de|do|da|del|la|el|al|of|upon|on|am|an|sur)?\s?[A-Z][\w'’.-]*)*)", text
    )
    candidates += caps
    # Hinglish: "Patna mein ...", "Mumbai ki ..."
    hm = re.search(r"([\w'-]+(?:\s[\w'-]+)?)\s+(?:mein|me|main|ki|ka|ke|par)\b", text, re.I)
    if hm:
        candidates.append(hm.group(1))
    for cand in candidates:
        cut = ""
        for seg in re.finditer(r"[^?.!,;:]+", cand):
            low = seg.group(0)
            pieces = [
                p
                for p in STOP_FOR_PLACE.split(low.casefold())
                if p and p.strip() and not STOP_FOR_PLACE.fullmatch(p.strip())
            ]
            kept_piece = next((p for p in pieces if TOPIC_WORDS.sub(" ", p).strip()), "")
            if kept_piece:
                start = low.casefold().find(kept_piece)
                cut = low[start : start + len(kept_piece)]
                break
        words = [w for w in re.split(r"\s+", cut.strip()) if w and not w.isdigit()]
        kept = []
        for i, w in enumerate(words):
            proper_tail = (
                i > 0
                and w[:1].isupper()
                and words[i - 1][:1].isupper()
                and bool(kept)
                and kept[-1] == words[i - 1]
            )
            if proper_tail or w.casefold() in NAME_PARTS or _place_word(w):
                kept.append(w)
        phrase = " ".join(kept).strip(" '\"-")
        core = TOPIC_WORDS.sub(" ", phrase.casefold()).strip()
        if len(core) >= 2 and phrase.casefold() not in GENERIC_PLACES:
            return re.sub(r"^(the|in|near|around|of|at)\s+", "", phrase, flags=re.I)
    return ""


@lru_cache(maxsize=1)
def _countries() -> tuple:
    world = []
    for path in sorted((crop_atlas.DATA_DIR / "geo").glob("*_adm1.json")):
        try:
            shapes = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        iso3 = path.name.split("_")[0].upper()
        for item in shapes:
            for outer, *holes in _polygons(item.get("g") or {}):
                if not outer:
                    continue
                xs, ys = [p[0] for p in outer], [p[1] for p in outer]
                world.append((iso3, (min(xs), min(ys), max(xs), max(ys)), outer, holes))
    return tuple(world)


def _country_exact(lon: float, lat: float) -> str:
    for iso3, (w, s, e, n), outer, holes in _countries():
        if (
            w <= lon <= e
            and s <= lat <= n
            and _inside_ring(lon, lat, outer)
            and not any(_inside_ring(lon, lat, h) for h in holes)
        ):
            return iso3
    return ""


def country_at(lon: float, lat: float) -> str:
    """ISO3 code of the country at a point; coastal cities (Lagos, Mumbai) may sit just outside the simplified
    outlines, so nearby points up to ~15 km away are tried too ('' far out at sea)."""
    for d in (0.0, 0.05, 0.1, 0.15):
        for dx, dy in (
            ((0, 0),) if d == 0 else ((d, 0), (-d, 0), (0, d), (0, -d), (d, d), (-d, -d), (d, -d), (-d, d))
        ):
            iso3 = _country_exact(lon + dx, lat + dy)
            if iso3:
                return iso3
    return ""


KIND_OF = {"country": "country", "state": "state", "province": "state", "region": "state", "county": "state"}


async def find_place(phrase: str) -> PlaceOut | None:
    if not phrase:
        return None
    try:
        found = await search_place(phrase)
    except HTTPException as exc:
        if exc.status_code == 422:
            return None
        raise
    if not found:
        return None
    top = found[0]
    lat, lon = top["center"]
    kind = KIND_OF.get(
        top.get("kind", ""),
        "city"
        if top.get("kind")
        in {
            "city",
            "town",
            "village",
            "suburb",
            "municipality",
            "hamlet",
            "neighbourhood",
            "quarter",
            "borough",
            "city district",
        }
        else "area",
    )
    iso3 = country_at(lon, lat)
    name = top["label"].split(",")[0].strip()
    return PlaceOut(
        label=top["label"],
        name=name,
        kind=kind,
        center=[lat, lon],
        bbox=top["bbox"],
        country=iso3,
        country_name=top["label"].split(",")[-1].strip() if "," in top["label"] else name,
    )


def nearest_farmland(lat: float, lon: float, half_km: float = 12.0) -> tuple[float, float, float] | None:
    """Centre of the ~1 km square with the most cropland (ESA WorldCover) near a town centre, as
    (lat, lon, km away). "Farms near Fresno" must look at fields, not at downtown Fresno. None if unreadable."""
    import math

    import numpy as np
    from scipy.ndimage import uniform_filter

    from . import worldcover

    dlat = half_km / 110.574
    dlon = half_km / (111.320 * max(0.1, math.cos(math.radians(lat))))
    bbox = (lon - dlon, lat - dlat, lon + dlon, lat + dlat)
    size = 240  # 100 m pixels over 24 km
    try:
        codes = worldcover.read_codes(bbox, size=size)
    except Exception:  # noqa: BLE001 - the box then stays on the place itself
        return None
    if codes is None:
        return None
    crop = uniform_filter((codes == 40).astype("float32"), size=10)
    if crop.max() < 0.5:
        return None
    rows, cols = np.mgrid[0:size, 0:size]
    centre = (size - 1) / 2
    km = np.hypot(rows - centre, cols - centre) * (2 * half_km / size)
    if crop[int(centre), int(centre)] >= 0.6:
        return lat, lon, 0.0
    score = np.where(crop >= 0.6, km, np.inf)
    if not np.isfinite(score).any():
        score = np.where(crop >= 0.5, km, np.inf)
    r, c = np.unravel_index(int(np.argmin(score)), score.shape)
    new_lat = bbox[3] - (r + 0.5) * (2 * dlat / size)
    new_lon = bbox[0] + (c + 0.5) * (2 * dlon / size)
    return round(float(new_lat), 5), round(float(new_lon), 5), round(float(km[r, c]), 1)


def nearest_floodplain(lat: float, lon: float, bbox: list[float]) -> tuple[float, float, float] | None:
    """For a big place (a state or a whole country), the ~10 km square nearest its centre that has a river or
    wetland next to farmland or town (where river floods happen), as (lat, lon, km away). None if unreadable."""
    import math

    import numpy as np
    from scipy.ndimage import uniform_filter

    from . import worldcover

    w, s_, e, n = bbox
    half = 1.0  # look at most ~110 km from the centre
    box = (max(w, lon - half), max(s_, lat - half), min(e, lon + half), min(n, lat + half))
    size = 220  # about 1 km pixels
    try:
        codes = worldcover.read_codes(box, size=size)
    except Exception:  # noqa: BLE001
        return None
    if codes is None:
        return None
    wet = uniform_filter(np.isin(codes, (80, 90)).astype("float32"), size=10)
    used = uniform_filter(np.isin(codes, (40, 50)).astype("float32"), size=10)
    good = (wet >= 0.03) & (wet <= 0.5) & (used >= 0.3)
    if not good.any():
        return None
    rows, cols = np.mgrid[0:size, 0:size]
    ky = (box[3] - box[1]) * 110.574 / size
    kx = (box[2] - box[0]) * 111.32 * max(0.1, math.cos(math.radians(lat))) / size
    cy = (box[3] - lat) / (box[3] - box[1]) * size
    cx = (lon - box[0]) / (box[2] - box[0]) * size
    km = np.hypot((rows - cy) * ky, (cols - cx) * kx)
    r, c = np.unravel_index(int(np.argmin(np.where(good, km, np.inf))), km.shape)
    new_lat = box[3] - (r + 0.5) * (box[3] - box[1]) / size
    new_lon = box[0] + (c + 0.5) * (box[2] - box[0]) / size
    return round(float(new_lat), 5), round(float(new_lon), 5), round(float(km[r, c]), 0)


AREA_ROUTES = {
    "flood_now",
    "flood_risk",
    "monsoon",
    "farm",
    "crop_type",
    "landcover",
    "current",
    "change",
    "sar",
}
COUNTRY_OK = {"night_lights", "crop_atlas", "places"}


def describe(route: str, plan: AskOut) -> str:
    where = plan.place.label.split(",")[0] if plan.place else "the selected area"
    if (
        plan.place
        and plan.place.kind != "country"
        and plan.place.country_name
        and plan.place.country_name != where
    ):
        where = f"{where}, {plan.place.country_name}"
    words = {
        "flood_now": f"Is {where} flooded now? Comparing the newest radar picture with a dry-season one.",
        "flood_risk": f"How likely is {where} to flood in a big flood year, and why.",
        "monsoon": f"Rainy-season floods in {where}: where water spread in the latest rainy season.",
        "farm": f"How healthy the farmland in {where} is, month by month over the last year.",
        "crop_type": f"Which crop the fields in {where} grow.",
        "crop_atlas": f"Where {(plan.crop or 'the crop').replace('_', ' ')} is grown in {where}.",
        "landcover": f"What the land in {where} is made of: trees, crops, water, built-up and more.",
        "current": f"How much {({'ndvi': 'greenery', 'ndwi': 'surface water', 'ndbi': 'built-up land'})[plan.index or 'ndvi']} {where} has today.",
        "change": f"How {({'ndvi': 'greenery', 'ndwi': 'surface water', 'ndbi': 'built-up land'})[plan.index or 'ndvi']} in {where} changed from {plan.before_year} to {plan.after_year}.",
        "sar": f"Radar measurements for {where} (works through clouds and at night).",
        "night_lights": (
            f"How bright {where} is at night from {plan.before_year} to {plan.after_year} (NASA Black Marble)."
            if plan.before_year and plan.after_year
            else f"How bright {where} is at night over the years (NASA Black Marble)."
        ),
        "city_report": f"City report for {where}: built-up land, trees, water, green plants, heat, night lights and flood risk, {plan.before_year}–{plan.after_year}.",
        "places": "Comparing many places at once.",
    }
    return words[route]


async def plan_question(body: AskIn) -> AskOut:
    raw = body.question
    text = normalise(raw)
    letters = [c for c in raw if c.isalpha()]
    if letters and sum(1 for c in letters if c.isascii()) < len(letters) / 2:
        raise HTTPException(422, cannot("", raw) or "Please ask in English.")
    if len(re.findall(r"[a-z]{2,}", text)) < 2 and not re.search(r"[a-z]{4,}", text):
        raise HTTPException(
            422,
            "Please ask a full question, for example “Is Lagos at risk of flooding?” or “How green is Nairobi?”.",
        )
    # The words as typed first: spelling correction turns "weather" into "water" and would answer the wrong thing.
    message = cannot(raw.lower(), raw) or cannot(text, raw)
    if message:
        raise HTTPException(422, message)
    route, notes = pick_route(text)
    if not route:
        raise HTTPException(
            422,
            "SatQuery could not tell what to check. Ask about floods, flood risk, rainy-season floods, crops, farm health, "
            "land cover, greenery, water, city growth or night lights, for example “Is Dhaka flooded right now?”.",
        )
    page, page_title = PAGES[route]
    plan = AskOut(route=route, page=page, page_title=page_title, summary="", notes=notes)
    notes = plan.notes  # the model keeps its own copy: later notes must go into that list
    if route == "places":
        plan.summary = describe(route, plan)
        return plan
    this_year = date.today().year
    years = years_in(text)
    if route == "change":
        plan.index = next((k for k, p in INDEX_CUES.items() if _has(text, p)), "ndvi")
        if len(years) >= 2:
            plan.before_year, plan.after_year = years[0], years[-1]
        elif len(years) == 1:
            plan.before_year, plan.after_year = (
                years[0],
                this_year - 1 if years[0] < this_year - 1 else this_year,
            )
        else:
            plan.before_year, plan.after_year = 2017, this_year - 1
            notes.append(f"No years were named, so {plan.before_year} is compared with {plan.after_year}.")
        if plan.before_year < 2017:
            notes.append(f"Sentinel-2 pictures start in 2017, so {plan.before_year} was moved to 2017.")
            plan.before_year = 2017
        if plan.before_year >= plan.after_year:
            raise HTTPException(
                422, "Please name two different years from 2017 on, for example “between 2018 and 2024”."
            )
    elif route == "night_lights":
        from .nightlights import FIRST_YEAR, latest_year

        newest = latest_year()
        if years:
            if len(years) >= 2:
                first, last = years[0], years[-1]
            elif years[0] >= newest:
                first, last = max(FIRST_YEAR, years[0] - 5), years[0]
            else:
                first, last = years[0], newest
            if first < FIRST_YEAR:
                notes.append(
                    f"Night-light records start in {FIRST_YEAR}, so {first} was moved to {FIRST_YEAR}."
                )
            if last > newest:
                notes.append(f"The newest night-light year is {newest}, so {last} was moved to {newest}.")
            first, last = max(FIRST_YEAR, min(first, newest)), max(FIRST_YEAR, min(last, newest))
            plan.before_year, plan.after_year = min(first, last), max(first, last)
    elif route == "current":
        plan.index = next((k for k, p in INDEX_CUES.items() if _has(text, p)), "ndvi")
        if years:
            notes.append(
                "This shows the newest clear picture. For a past year, ask “… between 2018 and 2024”."
            )
    elif route == "city_report":
        last = this_year - 1
        plan.before_year = (
            years[0] if len(years) >= 2 else (years[0] if years and years[0] < last else last - 5)
        )
        plan.after_year = years[-1] if len(years) >= 2 else last
        if plan.before_year < 1985:
            plan.before_year = 1985
    elif route == "crop_atlas":
        plan.crop = crop_in(text)
        if not plan.crop:
            raise HTTPException(
                422, "Which crop? Ask for example “Where is rice grown in Vietnam?”. 40 crops are covered."
            )

    generic = _has(raw.casefold(), r"\b(this|my|here|selected)\b") and not re.search(
        r"\b(in|near|around|of|at)\s+[A-Z]", raw
    )
    phrase = "" if generic else place_phrase(raw)
    if phrase.casefold() in CONTINENTS or phrase.casefold().replace("all of ", "") in CONTINENTS:
        raise HTTPException(
            422,
            f"{phrase.title()} is too big for one satellite check (they cover up to about 100 km). Name a country, "
            "region or city, for example “How green is Nairobi?”.",
        )
    place = await find_place(phrase) if phrase else None
    if phrase and place is None:
        if body.area:
            notes.append(f"No place called “{phrase}” was found, so your selected area is used.")
        else:
            raise HTTPException(
                422,
                f"No place called “{phrase}” was found. Check the spelling, or choose the area on the map.",
            )
    if place is None and body.area:
        b = body.area.bbox
        place = PlaceOut(
            label=body.area.label or "Selected area",
            name=body.area.label or "Selected area",
            kind="area",
            center=[(b[1] + b[3]) / 2, (b[0] + b[2]) / 2],
            bbox=b,
            country=body.area.country,
            country_name="",
            from_question=False,
        )
    if place is None:
        raise HTTPException(
            422,
            "Which place? Name it in the question (for example “… in Nairobi”) or choose an area on the map first.",
        )
    if place.kind == "country" and route in AREA_ROUTES:
        notes.append(
            f"{place.name} is a whole country; satellite checks cover up to about 100 km, so an area at its "
            "centre is used. Name a city or region for a more useful answer."
        )
    if route == "crop_atlas" and not place.country:
        raise HTTPException(
            422, f"Could not tell which country {place.name} is in. Name the country, e.g. “… in Vietnam”."
        )
    live = not light_server.on()  # the two map reads below only help a live check (and need about 60 MB)
    if live and route in ("farm", "crop_type") and place.from_question and place.kind != "country":
        import asyncio

        found = await asyncio.to_thread(nearest_farmland, place.center[0], place.center[1])
        if found and found[2] > 0:
            place.center = [found[0], found[1]]
            notes.append(
                f"The centre of {place.name} is not farmland, so the nearest fields (about {found[2]:.0f} km "
                "away) are checked. Click the map to move the box."
            )
    if (
        live
        and route in ("flood_now", "monsoon")
        and place.from_question
        and place.kind in ("state", "country", "area")
        and max(place.bbox[2] - place.bbox[0], place.bbox[3] - place.bbox[1]) > 0.5
    ):
        import asyncio

        found = await asyncio.to_thread(nearest_floodplain, place.center[0], place.center[1], place.bbox)
        if found:
            place.center = [found[0], found[1]]
            notes.append(
                f"{place.name} is large, so a 10 km area by a river with fields or towns (where floods "
                f"usually happen), about {found[2]:.0f} km from its centre, is checked. Name a town for "
                "another spot, or click the map."
            )
    plan.place = place
    plan.summary = describe(route, plan)
    return plan


@router.post("/api/ask/route", response_model=AskOut)
async def ask_route(body: AskIn):
    """Turn a free-text question into the module, place and dates that answer it (rules, under a second)."""
    return await plan_question(body)
