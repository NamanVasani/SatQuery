"""The ready places of the light server, for scripts/record_ready.py.

page: the page key (lib/routes.ts). about: what the button says under the place name. The other fields are what
the page needs to ask the same question again; the recorder and the pages both read them.
"""

import math


def square(lat: float, lon: float, km: float) -> list[float]:
    """The same square the pages draw (lib/square-area.ts)."""
    dlat = km * 500 / 110_574
    dlon = km * 500 / (111_320 * max(0.1, math.cos(math.radians(lat))))
    return [round(lon - dlon, 5), round(lat - dlat, 5), round(lon + dlon, 5), round(lat + dlat, 5)]


def place(id, page, name, country, iso3, about, at=None, km=10.0, **fields):
    box = {"box": square(*at, km)} if at else {}
    return {"id": id, "page": page, "name": name, "country": country, "iso3": iso3, "about": about, **box, **fields}


AUTUMN = {"date_from": "2026-09-28", "date_to": "2026-12-26"}

PLACES = [
    place("flood-dhaka", "/flood", "Dhaka", "Bangladesh", "BGD", "River city in the dry months", (23.70, 90.45), 20),
    place("flood-bentiu", "/flood", "Bentiu", "South Sudan", "SDS", "Town surrounded by long-lasting water", (9.26, 29.80), 20),
    place("flood-hue", "/flood", "Hue", "Vietnam", "VNM", "River plain after heavy rain", (16.52, 107.55), 20),
    place("rain-sunamganj", "/monsoon", "Sunamganj", "Bangladesh", "BGD", "Wetland that fills every rainy season", (24.95, 91.35), 20, date_to="2026-08-31"),
    place("rain-tonlesap", "/monsoon", "Kampong Chhnang", "Cambodia", "KHM", "River plain when the lake is full", (12.30, 104.70), 20, date_to="2026-10-31"),
    place("risk-lagos", "/flood-risk", "Lagos", "Nigeria", "NGA", "Low coastal city around a lagoon", (6.55, 3.40), 50),
    place("risk-neworleans", "/flood-risk", "New Orleans", "United States", "USA", "City on a river delta", (30.0, -90.15), 50),
    place("risk-bangkok", "/flood-risk", "Bangkok", "Thailand", "THA", "Flat city on a river plain", (13.85, 100.55), 50),
    place("radar-singapore", "/radar", "Singapore Strait", "Singapore", "SGP", "Ships on a busy sea route", (1.22, 103.95), 50, question="ships", **AUTUMN),
    place("radar-tonlesap", "/radar", "Tonle Sap", "Cambodia", "KHM", "Water spread in the rainy season", (12.30, 104.70), 20, question="flood_change", date_from="2026-05-15", date_to="2026-10-15"),
    place("radar-kisumu", "/radar", "Kisumu", "Kenya", "KEN", "Open water on Lake Victoria", (-0.13, 34.70), 20, question="open_water", both=True, **AUTUMN),
    place("farm-fresno", "/farm", "Fresno", "United States", "USA", "Orchards and fields watered by canals", (36.70, -119.47), 5, months=12),
    place("farm-tanta", "/farm", "Tanta", "Egypt", "EGY", "Small fields in the Nile delta", (30.85, 31.05), 5, months=12),
    place("farm-lodi", "/farm", "Lodi", "Italy", "ITA", "Fields in the Po valley", (45.27, 9.50), 5, months=12),
    place("crop-beauce", "/crop-type", "Chartres", "France", "FRA", "Wheat country", (48.32, 1.65), 5, year=2025),
    place("crop-iowa", "/crop-type", "Ames, Iowa", "United States", "USA", "Maize and soybean fields", (42.10, -93.60), 5, year=2025),
    place("crop-ludhiana", "/crop-type", "Ludhiana", "India", "IND", "Wheat in winter, rice in summer", (30.80, 75.75), 5, year=2025),
    place("atlas-ethiopia", "/crop-atlas", "Coffee", "Ethiopia", "ETH", "The home of coffee", crop="coffee"),
    place("atlas-vietnam", "/crop-atlas", "Rice", "Vietnam", "VNM", "Rice in the river deltas", crop="rice"),
    place("atlas-france", "/crop-atlas", "Wheat", "France", "FRA", "A big wheat country", crop="wheat"),
    place("green-luxor", "/analysis", "Luxor", "Egypt", "EGY", "How green: fields along the Nile", (25.72, 32.62), 20, question="vegetation", **AUTUMN),
    place("green-naivasha", "/analysis", "Naivasha", "Kenya", "KEN", "How much water: a lake with flower farms", (-0.77, 36.35), 20, question="open_water", **AUTUMN),
    place("green-mexico", "/analysis", "Mexico City", "Mexico", "MEX", "How built-up: a very large city", (19.40, -99.15), 20, question="built_up", **AUTUMN),
    place("change-mead", "/change", "Lake Mead", "United States", "USA", "Water, 2018 and 2024", (36.43, -114.36), 20, before_year=2018, after_year=2024, index="ndwi"),
    place("change-cairo", "/change", "New Administrative Capital", "Egypt", "EGY", "A new city in the desert, 2017 and 2025", (30.01, 31.72), 20, before_year=2017, after_year=2025, index="ndbi"),
    place("land-capetown", "/landcover", "Cape Town", "South Africa", "ZAF", "City, mountain and sea", (-33.96, 18.46), 20, scene_questions=["Highlight water"], **AUTUMN),
    place("land-istanbul", "/landcover", "Istanbul", "Turkey", "TUR", "City, forest and two seas", (41.08, 29.05), 20, scene_questions=["Highlight water"], **AUTUMN),
    place("night-kyiv", "/night-lights", "Kyiv", "Ukraine", "UKR", "Lights before and during the war", (50.45, 30.52), 50, start_year=2015, end_year=2025),
    place("night-dubai", "/night-lights", "Dubai", "United Arab Emirates", "ARE", "Lights keep growing", (25.12, 55.25), 50, start_year=2015, end_year=2025),
    place("night-korea", "/night-lights", "South Korea", "South Korea", "KOR", "The whole country", start_year=2015, end_year=2025),
    place("city-santiago", "/city-report", "Santiago", "Chile", "CHL", "City under the Andes", (-33.42, -70.68), 20, before_year=2018, after_year=2023),
    place("city-dubai", "/city-report", "Dubai", "United Arab Emirates", "ARE", "Fast growth on bare land", (25.10, 55.22), 20, before_year=2018, after_year=2023),
    place("city-austin", "/city-report", "Austin", "United States", "USA", "A growing city", (30.27, -97.74), 20, before_year=2018, after_year=2023),
]
