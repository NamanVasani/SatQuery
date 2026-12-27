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
    place("flood-dhaka", "/flood", "Dhaka", "Bangladesh", "BGD", "", (23.70, 90.45), 20),
    place("flood-bentiu", "/flood", "Bentiu", "South Sudan", "SSD", "", (9.26, 29.80), 20),
    place("flood-kotabharu", "/flood", "Kota Bharu", "Malaysia", "MYS", "", (6.05, 102.22), 20),
    place("flood-somerset", "/flood", "Somerset Levels", "United Kingdom", "GBR", "", (51.06, -2.90), 20),
    place("flood-hue", "/flood", "Hue", "Vietnam", "VNM", "", (16.52, 107.55), 20),
    place("rain-sylhet", "/monsoon", "Sunamganj", "Bangladesh", "BGD", "", (24.95, 91.35), 20, date_to="2026-08-31"),
    place("rain-tonlesap", "/monsoon", "Kampong Chhnang", "Cambodia", "KHM", "", (12.30, 104.70), 20, date_to="2026-10-31"),
    place("rain-lokoja", "/monsoon", "Lokoja", "Nigeria", "NGA", "", (7.75, 6.75), 20, date_to="2026-09-30"),
    place("risk-lagos", "/flood-risk", "Lagos", "Nigeria", "NGA", "", (6.55, 3.40), 50),
    place("risk-neworleans", "/flood-risk", "New Orleans", "United States of America", "USA", "", (30.0, -90.15), 50),
    place("risk-bangkok", "/flood-risk", "Bangkok", "Thailand", "THA", "", (13.85, 100.55), 50),
    place("radar-singapore", "/radar", "Singapore Strait", "Singapore", "SGP", "", (1.22, 103.90), 10, question="ships", **AUTUMN),
    place("radar-tonlesap", "/radar", "Tonle Sap", "Cambodia", "KHM", "", (12.30, 104.70), 20, question="flood_change", both=True, date_from="2026-05-15", date_to="2026-10-15"),
    place("radar-kisumu", "/radar", "Lake Victoria at Kisumu", "Kenya", "KEN", "", (-0.13, 34.70), 20, question="open_water", both=True, **AUTUMN),
    place("farm-fresno", "/farm", "Fresno", "United States of America", "USA", "", (36.62, -120.05), 5, months=12),
    place("farm-nile", "/farm", "Tanta", "Egypt", "EGY", "", (30.85, 31.05), 5, months=12),
    place("farm-lodi", "/farm", "Lodi", "Italy", "ITA", "", (45.27, 9.50), 5, months=12),
    place("crop-beauce", "/crop-type", "Chartres", "France", "FRA", "", (48.32, 1.65), 5, year=2025),
    place("crop-iowa", "/crop-type", "Ames, Iowa", "United States of America", "USA", "", (42.10, -93.60), 5, year=2025),
    place("crop-ludhiana", "/crop-type", "Ludhiana", "India", "IND", "", (30.80, 75.75), 5, year=2025),
    place("atlas-ethiopia", "/crop-atlas", "Coffee", "Ethiopia", "ETH", "", crop="coffee"),
    place("atlas-vietnam", "/crop-atlas", "Rice", "Vietnam", "VNM", "", crop="rice"),
    place("atlas-france", "/crop-atlas", "Wheat", "France", "FRA", "", crop="wheat"),
    place("green-luxor", "/analysis", "Luxor", "Egypt", "EGY", "", (25.72, 32.62), 20, question="vegetation", **AUTUMN),
    place("green-kisumu", "/analysis", "Naivasha", "Kenya", "KEN", "", (-0.77, 36.35), 20, question="open_water", **AUTUMN),
    place("green-madrid", "/analysis", "Mexico City", "Mexico", "MEX", "", (19.40, -99.15), 20, question="built_up", **AUTUMN),
    place("change-mead", "/change", "Lake Mead", "United States of America", "USA", "", (36.43, -114.36), 20, before_year=2018, after_year=2024, index="ndwi"),
    place("change-cairo", "/change", "New Administrative Capital", "Egypt", "EGY", "", (30.01, 31.72), 20, before_year=2017, after_year=2025, index="ndbi"),
    place("change-rondonia", "/change", "Porto Velho", "Brazil", "BRA", "", (-9.35, -64.35), 20, before_year=2018, after_year=2025, index="ndvi"),
    place("land-capetown", "/landcover", "Cape Town", "South Africa", "ZAF", "", (-33.96, 18.46), 20, scene_questions=["Describe this scene", "Highlight water"], **AUTUMN),
    place("land-istanbul", "/landcover", "Istanbul", "Turkey", "TUR", "", (41.08, 29.05), 20, scene_questions=["Describe this scene", "Highlight water"], **AUTUMN),
    place("night-kyiv", "/night-lights", "Kyiv", "Ukraine", "UKR", "", (50.45, 30.52), 50, start_year=2015, end_year=2025),
    place("night-dubai", "/night-lights", "Dubai", "United Arab Emirates", "ARE", "", (25.12, 55.25), 50, start_year=2015, end_year=2025),
    place("night-korea", "/night-lights", "South Korea", "South Korea", "KOR", "", start_year=2015, end_year=2025),
    place("city-lagos", "/city-report", "Lagos", "Nigeria", "NGA", "", (6.52, 3.40), 20, before_year=2018, after_year=2023),
    place("city-shenzhen", "/city-report", "Dubai", "United Arab Emirates", "ARE", "", (25.10, 55.22), 20, before_year=2018, after_year=2023),
    place("city-austin", "/city-report", "Austin", "United States of America", "USA", "", (30.27, -97.74), 20, before_year=2018, after_year=2023),
]
