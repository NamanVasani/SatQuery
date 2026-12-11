"""Built-in English place lists for planet chat ("Ask the Earth").

Each city is a fixed box of about 33 x 33 km (0.3 degrees) around its centre, so every place in a
ranking is measured over the same-sized area. Centres are rounded city-centre coordinates
(OpenStreetMap). City order in the groups:

* india_biggest_cities: urban agglomerations by population, Census of India 2011.
* world_megacities: urban agglomerations by population, UN World Urbanization Prospects 2018.

A state name expands to the listed cities in that state (whole states are far larger than the
2-degree processing limit, so they are never measured as one box).
"""

from __future__ import annotations

HALF_SIDE_DEG = 0.15

# name: (latitude, longitude, country)
CITIES: dict[str, tuple[float, float, str]] = {
    "Mumbai": (19.076, 72.878, "India"),
    "Delhi": (28.614, 77.209, "India"),
    "Kolkata": (22.573, 88.364, "India"),
    "Chennai": (13.083, 80.271, "India"),
    "Bengaluru": (12.972, 77.595, "India"),
    "Hyderabad": (17.385, 78.487, "India"),
    "Ahmedabad": (23.023, 72.571, "India"),
    "Pune": (18.520, 73.857, "India"),
    "Surat": (21.170, 72.831, "India"),
    "Jaipur": (26.912, 75.787, "India"),
    "Lucknow": (26.847, 80.947, "India"),
    "Kanpur": (26.449, 80.331, "India"),
    "Nagpur": (21.146, 79.088, "India"),
    "Indore": (22.720, 75.858, "India"),
    "Bhopal": (23.260, 77.413, "India"),
    "Patna": (25.594, 85.138, "India"),
    "Visakhapatnam": (17.687, 83.219, "India"),
    "Vadodara": (22.307, 73.181, "India"),
    "Guwahati": (26.144, 91.736, "India"),
    "Kochi": (9.931, 76.267, "India"),
    "Chandigarh": (30.733, 76.779, "India"),
    "Coimbatore": (11.017, 76.956, "India"),
    "Thiruvananthapuram": (8.524, 76.936, "India"),
    "Bhubaneswar": (20.296, 85.825, "India"),
    "Tokyo": (35.682, 139.759, "Japan"),
    "Shanghai": (31.230, 121.474, "China"),
    "Sao Paulo": (-23.551, -46.633, "Brazil"),
    "Mexico City": (19.433, -99.133, "Mexico"),
    "Cairo": (30.044, 31.236, "Egypt"),
    "Beijing": (39.904, 116.407, "China"),
    "Dhaka": (23.811, 90.413, "Bangladesh"),
    "Osaka": (34.694, 135.502, "Japan"),
    "Karachi": (24.861, 67.010, "Pakistan"),
    "Lagos": (6.524, 3.379, "Nigeria"),
    "Jakarta": (-6.208, 106.846, "Indonesia"),
    "Istanbul": (41.008, 28.978, "Turkey"),
    "London": (51.507, -0.128, "United Kingdom"),
    "New York": (40.713, -74.006, "United States"),
}

# Other English spellings people type.
ALIASES = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "calcutta": "Kolkata",
    "madras": "Chennai",
    "new delhi": "Delhi",
    "vizag": "Visakhapatnam",
    "trivandrum": "Thiruvananthapuram",
    "cochin": "Kochi",
    "baroda": "Vadodara",
    "são paulo": "Sao Paulo",
    "new york city": "New York",
}

GROUPS: dict[str, dict] = {
    "india_biggest_cities": {
        "label": "India's biggest cities (Census 2011 urban agglomerations)",
        "places": ["Mumbai", "Delhi", "Kolkata", "Chennai", "Bengaluru", "Hyderabad", "Ahmedabad", "Pune", "Surat", "Jaipur"],
    },
    "world_megacities": {
        "label": "World's biggest cities (UN World Urbanization Prospects 2018)",
        "places": ["Tokyo", "Delhi", "Shanghai", "Sao Paulo", "Mexico City", "Cairo", "Mumbai", "Beijing", "Dhaka", "Osaka"],
    },
}  # fmt: skip

STATES: dict[str, list[str]] = {
    "Maharashtra": ["Mumbai", "Pune", "Nagpur"],
    "Gujarat": ["Ahmedabad", "Surat", "Vadodara"],
    "Karnataka": ["Bengaluru"],
    "Tamil Nadu": ["Chennai", "Coimbatore"],
    "Kerala": ["Kochi", "Thiruvananthapuram"],
    "Uttar Pradesh": ["Lucknow", "Kanpur"],
    "Madhya Pradesh": ["Indore", "Bhopal"],
    "West Bengal": ["Kolkata"],
    "Telangana": ["Hyderabad"],
    "Rajasthan": ["Jaipur"],
    "Bihar": ["Patna"],
    "Assam": ["Guwahati"],
    "Andhra Pradesh": ["Visakhapatnam"],
    "Odisha": ["Bhubaneswar"],
    "Punjab": ["Chandigarh"],
}


def city_box(name: str) -> list[float]:
    """[west, south, east, north] of a built-in city."""
    lat, lon, _ = CITIES[name]
    return [
        round(lon - HALF_SIDE_DEG, 4),
        round(lat - HALF_SIDE_DEG, 4),
        round(lon + HALF_SIDE_DEG, 4),
        round(lat + HALF_SIDE_DEG, 4),
    ]


def canonical_city(text: str) -> str | None:
    """The built-in city for a typed name (case and common spellings ignored), else None."""
    key = " ".join(text.split()).casefold()
    if key in ALIASES:
        return ALIASES[key]
    return next((name for name in CITIES if name.casefold() == key), None)


def canonical_state(text: str) -> str | None:
    key = " ".join(text.split()).casefold()
    return next((name for name in STATES if name.casefold() == key), None)
