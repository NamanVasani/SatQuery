from app.infrastructure import box_area_km2, history_explanation
from app.models import InfrastructureYear


def year(y, count, area=None):
    return InfrastructureYear(year=y, building_count=count, building_area_km2=area, road_length_km=1, shop_count=0, amenity_count=0)


def test_exact_history_reports_footprint_share_and_flags_imports():
    bbox = [72.55, 23.0, 72.6, 23.05]
    records = [year(2023, 2489, 0.93), year(2024, 2509, 0.96), year(2025, 6415, 2.21)]
    text = history_explanation(records, bbox, exact=True)
    assert "2,489 on 1 Jan 2023 → 6,415 on 1 Jan 2025" in text
    assert "0.93 km² → 2.21 km²" in text
    share = 2.21 / box_area_km2(bbox)
    assert f"{share:.1%}" in text
    assert "2024→2025 (+3,906)" in text and "bulk import" in text
    assert "what was on OpenStreetMap on each date" in text


def test_free_mode_has_no_area_and_no_false_jump():
    records = [year(2020, 1000), year(2021, 1100)]
    text = history_explanation(records, [0, 0, 0.1, 0.1], exact=False)
    assert "km²" not in text and "Sudden" not in text and "by the year they were added" in text
