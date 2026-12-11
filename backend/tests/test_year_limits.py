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
