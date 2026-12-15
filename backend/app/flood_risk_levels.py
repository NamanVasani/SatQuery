"""The five flood-risk levels shown in the app (one place, used by the app, training and evaluation).

Cut points are on the calibrated probability that a ~1 km cell is flooded in a big flood year. They were
fixed before measuring anything on the held-out test regions or on the JRC water record.
"""

import numpy as np

LEVELS = [
    {"id": "very_low", "label": "Very low", "from": 0.0, "colour": (46, 160, 67, 70)},
    {"id": "low", "label": "Low", "from": 0.1, "colour": (163, 190, 60, 120)},
    {"id": "medium", "label": "Medium", "from": 0.2, "colour": (245, 190, 0, 160)},
    {"id": "high", "label": "High", "from": 0.5, "colour": (240, 110, 20, 190)},
    {"id": "very_high", "label": "Very high", "from": 0.8, "colour": (200, 30, 30, 215)},
]


def level_index(p) -> np.ndarray:
    """0 (very low) .. 4 (very high) for each probability."""
    return np.searchsorted([lv["from"] for lv in LEVELS[1:]], np.asarray(p), side="right")
