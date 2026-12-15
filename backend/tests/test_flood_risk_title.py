from app.flood_risk import area_title


def shares(**kw):
    base = {"very_low": 0.0, "low": 0.0, "medium": 0.0, "high": 0.0, "very_high": 0.0}
    base.update(kw)
    return base


def test_title_mentions_significant_very_high_share():
    assert area_title("very_low", shares(very_low=0.8, very_high=0.14, low=0.06)) == \
        "Mostly very low risk, but 14% is very high"


def test_title_mentions_high_share():
    assert area_title("low", shares(low=0.85, high=0.12, very_high=0.03)) == \
        "Mostly low risk, but 15% is high or very high"


def test_title_plain_when_small_or_high():
    assert area_title("very_low", shares(very_low=0.97, very_high=0.02)) == "Very low flood risk"
    assert area_title("high", shares(high=0.5)) == "High flood risk"
