from app.crop_world import season_text


def test_one_green_month_is_not_from_x_to_x():
    text = season_text([0.2, 0.7, 0.3], ["2023-04", "2023-05", "2023-06"])
    assert "green only in May 2023" in text
    assert "from May 2023 to May 2023" not in text


def test_green_span_keeps_from_to():
    text = season_text([0.6, 0.7, 0.65], ["2023-04", "2023-05", "2023-06"])
    assert "green from Apr 2023 to Jun 2023" in text
