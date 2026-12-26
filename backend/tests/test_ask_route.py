"""Ask SatQuery question router: right module, right place words, honest refusals (no network)."""

import asyncio

import pytest
from fastapi import HTTPException

from app import ask_route
from app.ask_route import AskIn, normalise, pick_route, place_phrase, plan_question

ROUTES = [
    ("Is Lagos at risk of flooding?", "flood_risk"),
    ("Is Dhaka flooded right now?", "flood_now"),
    ("how green is Nairobi", "current"),
    ("Did forest in Rondonia, Brazil shrink between 2018 and 2024?", "change"),
    ("What is the land made of around Berlin?", "landcover"),
    ("Which crop grows in the fields near Ludhiana?", "crop_type"),
    ("what is grown in the fields near Kano Nigeria", "crop_type"),
    ("Where is rice grown in Vietnam?", "crop_atlas"),
    ("How healthy are the farms near Fresno, California this season?", "farm"),
    ("When does the rainy season flood Assam?", "monsoon"),
    ("Is Kyiv darker at night than before the war?", "night_lights"),
    ("Compare Bengaluru 2018 vs 2024", "city_report"),
    ("Will Mumbai flood next year?", "flood_risk"),
    ("flod risk in jakarta", "flood_risk"),
    ("kya Patna mein baadh aayi hai?", "flood_now"),
    ("Mumbai mein hariyali kitni hai", "current"),
    ("Check for ships near Singapore with radar", "sar"),
    ("Which of the 5 biggest cities in India lost the most greenery?", "places"),
    ("Did the Aral Sea shrink between 2018 and 2024?", "change"),
    ("is ther flodding in Accra rite now", "flood_now"),
]


@pytest.mark.parametrize("question,route", ROUTES)
def test_routes(question, route):
    assert pick_route(normalise(question))[0] == route


@pytest.mark.parametrize(
    "question,place",
    [
        ("How much of Cairo is built-up?", "Cairo"),
        ("Did Lake Chad shrink between 2017 and 2023?", "Lake Chad"),
        ("Is the farmland in the Nile Delta healthy?", "Nile Delta"),
        ("Compare Bengaluru 2018 vs 2024", "Bengaluru"),
        ("Is Hamburg greener than in 2018?", "Hamburg"),
        ("are crops healthy around Iowa City?", "Iowa City"),
        ("is ther flodding in Accra rite now", "Accra"),
        ("kya Patna mein baadh aayi hai?", "Patna"),
        ("Is there water in this area?", ""),
    ],
)
def test_place_words(question, place):
    assert place_phrase(question) == place


def test_typo_fixer_leaves_ordinary_words():
    assert normalise("what crop") == "what crop"
    assert "sinking" in normalise("Is Mexico City sinking?")


@pytest.mark.parametrize(
    "question,words",
    [
        ("What will Delhi look like in 2040?", "already happened"),
        ("How many cars are in Paris?", "cannot count"),
        ("Is the water in Lake Victoria safe to drink?", "clean or safe"),
        ("Is Mexico City sinking?", "not measured"),
        ("Show me vegetation across all of Africa", "too big"),
        ("asdfgh", "could not tell"),
        ("बाढ़ कहाँ है", "English"),
    ],
)
def test_honest_refusals(question, words, monkeypatch):
    monkeypatch.setattr(ask_route, "find_place", _no_place)
    with pytest.raises(HTTPException) as err:
        asyncio.run(plan_question(AskIn(question=question)))
    assert err.value.status_code == 422 and words in err.value.detail


async def _no_place(phrase):
    return None


async def _fake_place(phrase):
    return ask_route.PlaceOut(
        label=f"{phrase}, Kenya",
        name=phrase,
        kind="city",
        center=[-1.29, 36.82],
        bbox=[36.6, -1.5, 37.0, -1.1],
        country="KEN",
        country_name="Kenya",
    )


def test_plan_uses_question_place_and_years(monkeypatch):
    monkeypatch.setattr(ask_route, "find_place", _fake_place)
    plan = asyncio.run(plan_question(AskIn(question="Is Nairobi greener than in 2018?")))
    assert plan.route == "change" and plan.index == "ndvi" and plan.before_year == 2018
    assert plan.place.name == "Nairobi" and plan.page == "/change"


def test_selected_area_used_when_no_place_named(monkeypatch):
    monkeypatch.setattr(ask_route, "find_place", _no_place)
    area = {"bbox": [36.7, -1.4, 36.9, -1.2], "label": "My area", "country": "KEN"}
    plan = asyncio.run(plan_question(AskIn(question="Is there water in this area?", area=area)))
    assert plan.route == "current" and plan.index == "ndwi" and not plan.place.from_question


def test_future_flood_question_gets_honest_note(monkeypatch):
    monkeypatch.setattr(ask_route, "find_place", _fake_place)
    plan = asyncio.run(plan_question(AskIn(question="Will Mombasa flood next year?")))
    assert plan.route == "flood_risk" and any("Nobody can say" in n for n in plan.notes)


def test_unknown_place_is_honest(monkeypatch):
    monkeypatch.setattr(ask_route, "find_place", _no_place)
    with pytest.raises(HTTPException) as err:
        asyncio.run(plan_question(AskIn(question="How green is Xyzzyville?")))
    assert "No place called" in err.value.detail


def test_city_in_country_keeps_the_city():
    # Live, 22 Dec: "Brasília in Brazil" measured a sample box in the middle of Brazil (99.8% forest).
    from app.ask_route import place_phrase

    assert place_phrase("How green is Brasília in Brazil right now?") == "Brasília, Brazil"
    assert place_phrase("Where is rice grown in fields in Vietnam?") == "Vietnam"
    assert place_phrase("Is Dhaka flooded right now?") == "Dhaka"


@pytest.mark.parametrize(
    "question",
    ["What is the weather in Delhi?", "weather forecast for Paris", "Will it rain in Lagos tomorrow?", "Is it sunny today in Rome?"],
)
def test_weather_questions_reach_the_no_forecast_answer(question):
    """Spelling correction read "weather" as "water" and answered with a water map."""
    import asyncio

    from fastapi import HTTPException

    from app.ask_route import AskIn, plan_question

    with pytest.raises(HTTPException) as error:
        asyncio.run(plan_question(AskIn(question=question)))
    assert "does not forecast the weather" in error.value.detail
