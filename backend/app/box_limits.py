"""Box size limits measured on the ground, not in raw degrees.

A degree of longitude shrinks with latitude (111 km at the equator, 79 km in Delhi, 56 km in Oslo), so a
"30 km" box is 0.27° wide in Chennai but 0.54° wide in Oslo. Limits written in degrees therefore refused
the larger box sizes away from the equator (bug: a listed box size "sometimes did not work").
Here the east-west side is compared after scaling by cos(latitude), so a limit means the same ground
distance everywhere.
"""

from __future__ import annotations

import math

TOLERANCE = 1e-6


def ground_degrees(west: float, south: float, east: float, north: float) -> tuple[float, float]:
    """(east-west side, north-south side) in degrees of latitude, i.e. about 111 km each."""
    lat = math.radians((south + north) / 2)
    return (east - west) * max(math.cos(lat), 0.01), north - south


def too_big(west: float, south: float, east: float, north: float, max_degrees: float) -> bool:
    """True when either side is longer on the ground than max_degrees of latitude (~111 km per degree)."""
    width, height = ground_degrees(west, south, east, north)
    return width > max_degrees + TOLERANCE or height > max_degrees + TOLERANCE


def too_small(west: float, south: float, east: float, north: float, min_degrees: float) -> bool:
    width, height = ground_degrees(west, south, east, north)
    return width < min_degrees - TOLERANCE or height < min_degrees - TOLERANCE
