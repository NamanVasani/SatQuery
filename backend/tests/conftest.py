"""Unit tests never depend on an operator's optional regional map cache."""
import pytest


@pytest.fixture(autouse=True)
def isolate_local_map_index(monkeypatch, tmp_path):
    monkeypatch.setattr('app.local_osm.MAP_INDEX_PATH', tmp_path / 'not-installed.sqlite')
    from app.config import Settings
    monkeypatch.setattr('app.infrastructure.get_settings', lambda: Settings(_env_file=None, ohsome_api_key=None))
