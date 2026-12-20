from app.city_report import meaning


def _report(built_a, built_b, name="Egypt"):
    return {
        "city": name,
        "land": {"year_a": 2018, "year_b": 2023},
        "metrics": {
            "a": {"built_pct": built_a},
            "b": {"built_pct": built_b},
            "change": {"built_pp": round(built_b - built_a, 1)},
        },
    }


def test_empty_area_is_not_called_a_city():
    text = meaning(_report(0.0, 0.0))
    assert "city" not in text.lower()
    assert "Egypt" not in text
    assert "almost no buildings" in text


def test_built_up_area_that_did_not_change():
    text = meaning(_report(60.0, 60.2, name="Hamburg"))
    assert "already built up" in text
    assert "settled city" not in text


def test_growing_area_does_not_repeat_the_place_name():
    text = meaning(_report(20.0, 30.0, name="India"))
    assert text.startswith("This area is growing fast")
    assert "India" not in text
