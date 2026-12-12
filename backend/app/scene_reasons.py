"""Plain reasons for "no satellite picture" answers (future dates, before launch, polar night, open ocean).

check_dates() runs before any Copernicus call, so impossible requests cost no quota.
no_scene_reason() runs only after a search came back empty and explains the most
likely cause instead of one generic "no matching scene" line.
"""

from datetime import date, datetime, timezone

from fastapi import HTTPException

from .models import SearchParams

# First usable public data of each mission.
SENTINEL2_START = date(2015, 6, 23)  # Sentinel-2A launch
SENTINEL1_START = date(2014, 10, 3)  # first Sentinel-1A GRD products
# Sentinel-2 photographs land between about 56 degrees south and 84 degrees north.
SENTINEL2_NORTH_LIMIT = 84.0


def _today() -> date:
    return datetime.now(timezone.utc).date()


def check_dates(params: SearchParams, mission: str = "sentinel-2") -> None:
    """Refuse (422) date windows that cannot contain any picture of this mission."""
    today = _today()
    name, start = (
        ("Sentinel-2 (colour/optical)", SENTINEL2_START)
        if mission == "sentinel-2"
        else ("Sentinel-1 (radar)", SENTINEL1_START)
    )
    if params.date_from > today:
        raise HTTPException(
            422,
            f"These dates are in the future (after {today:%d %b %Y}). Satellites can only show pictures "
            "that have already been taken. Pick dates up to today.",
        )
    if params.date_to < start:
        raise HTTPException(
            422,
            f"{name} pictures only exist from {start:%d %b %Y}. Your dates end before that, so there is "
            "nothing to analyse. Pick dates after the satellite started.",
        )


def _polar_night(params: SearchParams) -> bool:
    """True when the whole box is north of the Arctic or south of the Antarctic circle in its dark months."""
    months = set()
    day = params.date_from
    while day <= params.date_to and len(months) < 12:
        months.add(day.month)
        day = date(day.year + (day.month == 12), day.month % 12 + 1, 1)
    if params.south >= 66.5:
        return months <= {11, 12, 1}
    if params.north <= -66.5:
        return months <= {5, 6, 7}
    return False


def no_scene_reason(params: SearchParams, any_scene_exists: bool | None, mission: str = "sentinel-2") -> str:
    """Explain why a search found nothing. any_scene_exists: did a search ignoring the cloud limit find one?"""
    today = _today()
    if _polar_night(params):
        return (
            "This area is in polar night for these dates: the sun does not rise, so the colour (optical) "
            "satellite has no daylight picture. Try summer months, or use Radar Analysis, which works in the dark."
        )
    if mission == "sentinel-2" and params.south > SENTINEL2_NORTH_LIMIT:
        return (
            "Sentinel-2 does not photograph this far north (beyond about 84 degrees). Pick an area further "
            "south, or try Radar Analysis."
        )
    if any_scene_exists is False:
        from .country_check import OPEN_SEA_MESSAGE, on_land  # local: country_check imports models

        # Same plain open-sea message on every module (bug: Radar and Land cover said "... or a very short
        # date range" while Optical said "open sea").
        if not on_land(params.west, params.south, params.east, params.north):
            return OPEN_SEA_MESSAGE
        return (
            "No satellite picture exists for this spot in these dates. This usually means open ocean far from "
            "land (Sentinel satellites mostly photograph land and coasts) or a very short date range. Move the "
            "box over land or a coast, or widen the dates."
        )
    if any_scene_exists and mission == "sentinel-2":
        return (
            f"Pictures exist here, but every one is cloudier than your {params.max_cloud_cover:g}% cloud limit "
            "(common in monsoon or winter). Raise the cloud limit or widen the dates, or use Radar Analysis, "
            "which sees through cloud."
        )
    if params.date_to > today:
        return (
            "No picture was found yet: part of your dates is in the future and the newest picture may still be "
            "processing. Widen the dates further back."
        )
    if mission == "sentinel-2":
        return "No low-cloud Sentinel-2 picture was found for this area and dates. Widen the dates or raise the cloud limit."
    return (
        "No Sentinel-1 radar picture with both channels was found for this area and dates. Widen the dates; "
        "radar passes every few days over most land, less often over oceans and polar areas."
    )
