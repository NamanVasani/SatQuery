"""Year limits follow the calendar, so January never needs a code edit."""
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models import InfrastructureHistoryRequest

BOX = {"west": 72.5, "south": 22.9, "east": 72.7, "north": 23.1}


def test_building_history_accepts_current_year():
    req = InfrastructureHistoryRequest(**BOX, year_from=2017, year_to=date.today().year)
    assert req.year_to == date.today().year


def test_building_history_defaults_to_current_year():
    assert InfrastructureHistoryRequest(**BOX).year_to == date.today().year


def test_building_history_refuses_future_year():
    with pytest.raises(ValidationError):
        InfrastructureHistoryRequest(**BOX, year_from=2017, year_to=date.today().year + 1)


def test_history_year_dropdowns_are_not_a_fixed_list():
    src = (Path(__file__).resolve().parents[2] / "components" / "observation-settings.tsx").read_text()
    assert "length: 10 }" not in src
    assert src.count("new Date().getFullYear() - 2016") == 2


def test_hd_picture_sizes_allowed_and_default():
    from app.models import ALLOWED_SIZES, ImageRequest
    assert 1080 in ALLOWED_SIZES and 1920 in ALLOWED_SIZES
    req = ImageRequest(**BOX, date_from="2026-01-01", date_to="2026-02-01")
    assert (req.width, req.height) == (1920, 1920)
    ImageRequest(**BOX, date_from="2026-01-01", date_to="2026-02-01", width=1920, height=1920)
    with pytest.raises(ValidationError):
        ImageRequest(**BOX, date_from="2026-01-01", date_to="2026-02-01", width=4000, height=4000)


def test_no_picture_size_buttons_in_ui():
    src = (Path(__file__).resolve().parents[2] / "components" / "observation-settings.tsx").read_text()
    assert "resolution-toggle" not in src and "Fast 512" not in src and "HD 1080" not in src
