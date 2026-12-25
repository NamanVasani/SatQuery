"""Source checks for UI fixes that have no JS test runner (land cover, night lights, admin)."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT / "components").is_dir():
    pytest.skip("frontend sources not present", allow_module_level=True)


def read(rel: str) -> str:
    return (ROOT / rel).read_text()


def test_landcover_gaps_are_striped_not_black():
    panel, css = read("components/evidence-panel.tsx"), read("app/globals.css")
    assert panel.count("result-image nodata-hatch") == 3  # picture, our model, official WorldCover map
    assert "no satellite data here" in panel
    assert ".result-image.nodata-hatch img" in css and "repeating-linear-gradient" in css


def test_night_map_uses_real_free_nasa_tiles_and_tiles_are_not_stretched():
    view, css = read("components/night-lights-view.tsx"), read("components/insights.module.css")
    assert "NightLightsMap" in view and "free_map" in view
    # `.maps img { width: 100% }` used to stretch every Leaflet tile (dim, seamed map).
    assert ".maps img" not in css and ".maps > figure > img" in css
    assert "cartocdn" not in read("components/night-lights-map.tsx")  # needs an API key now


def test_admin_page_fixes():
    admin = read("app/admin/page.tsx")
    assert "<h1>Admin</h1>" in admin and '<h2 id="users-title">Users</h2>' in admin
    shell = read("components/module-shell.tsx")
    # Owner removed the "Backup source" chip and sidebar note (25 Dec 2026).
    assert "service-banner-info" in shell and "Backup source" not in shell and "sidebar-backup-note" not in shell
    providers = read("components/imagery-providers-card.tsx")
    assert providers.count('className="order-button"') == 2 and "ArrowUp" in providers
    key = read("components/satellite-key-card.tsx")
    assert "No end date set" in key and "expiry-input-empty" in key
