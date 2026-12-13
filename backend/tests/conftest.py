"""Unit tests never depend on an operator's optional regional map cache."""
import os

import pytest

POSTGRES_URL = os.environ.get("SATQUERY_TEST_POSTGRES_URL", "")


@pytest.fixture(autouse=True)
def isolate_accounts(monkeypatch, tmp_path):
    """Older API tests call endpoints without signing in; tests/test_accounts.py turns auth on."""
    from app import accounts, main
    monkeypatch.setattr(main.settings, 'auth_required', False)
    monkeypatch.setattr(main.settings, 'satquery_db_path', str(tmp_path / 'accounts.sqlite3'))
    # SATQUERY_TEST_POSTGRES_URL set: the same account tests run against PostgreSQL
    # (CI starts a throwaway Postgres; see .github/workflows/ci.yml).
    if POSTGRES_URL:
        from pydantic import SecretStr
        monkeypatch.setattr(main.settings, 'database_url', SecretStr(POSTGRES_URL))
        with accounts.connect() as db:
            db.execute('TRUNCATE users, sessions, reports, report_images, app_settings RESTART IDENTITY CASCADE')
    else:
        monkeypatch.setattr(main.settings, 'database_url', None)
    accounts._failures.clear()
    main.request_times.clear()
    main.user_request_times.clear()
    main._satellite_status.clear()
    from app import key_store
    key_store.clear_cache()
    monkeypatch.setenv('SATQUERY_SECRET_KEY', 'test-only-encryption-passphrase')


@pytest.fixture(autouse=True)
def isolate_local_map_index(monkeypatch, tmp_path):
    from app.assistant import clear_plan_cache
    clear_plan_cache()
    monkeypatch.setattr('app.local_osm.MAP_INDEX_PATH', tmp_path / 'not-installed.sqlite')
    from app.config import Settings
    monkeypatch.setattr('app.infrastructure.get_settings', lambda: Settings(_env_file=None, ohsome_api_key=None))
    # Keep keyless legacy-provider tests valid regardless of today's date.
    from datetime import datetime, timezone
    monkeypatch.setattr('app.infrastructure.LEGACY_OHSOME_SUNSET', datetime(9999, 1, 1, tzinfo=timezone.utc))


# Trained weights (ONNX files and the frozen U-Net checkpoint) are kept out of
# Git. These tests exercise real model inference, so a fresh clone or CI run
# skips them with a clear reason instead of reporting false failures.
from pathlib import Path

_MODELS = Path(__file__).resolve().parents[1] / 'models'
_WEIGHT_TESTS = {
    'test_caption.py': ['test_caption_has_distinct_model_and_input_provenance', 'test_caption_cannot_invent_acquisition_source_or_date'],
    'test_change_vqa.py': ['test_normal_sentence_plan_and_distinct_model_provenance', 'test_identical_inputs_do_not_create_a_learned_change_claim', 'test_change_qa_runtime_failure_preserves_measured_difference'],
    'test_satellite_model.py': ['test_frozen_architecture_normalization_and_predictions_match', 'test_exported_model_retains_frozen_normalization_and_predictions'],
    'test_upload_pair.py': ['test_pair_measures_known_difference_and_preserves_sources', 'test_pair_upload_endpoint'],
    'test_vqa.py': ['test_vqa_rejects_untrained_or_unmeasurable_questions', 'test_learned_uploaded_answer_has_distinct_model_and_input_provenance', 'test_vqa_failure_preserves_valid_class_output'],
    'test_vrs_vqa.py': ['test_aerial_specialist_is_explicit_and_preserves_rgb_workflow', 'test_missing_optional_aerial_head_does_not_hide_valid_classes', 'test_unreferenced_benchmark_tiff_is_question_only_not_geographic_analysis'],
}


def _weights_present() -> bool:
    onnx = list(_MODELS.glob('*.onnx'))
    satellite = Path(__file__).resolve().parents[1] / 'validation'
    return len(onnx) >= 8 and any(satellite.glob('**/*.pt'))


def pytest_collection_modifyitems(config, items):
    if _weights_present():
        return
    skip = pytest.mark.skip(reason='trained model weights not installed (kept out of Git); see README')
    for item in items:
        if item.originalname in _WEIGHT_TESTS.get(Path(str(item.fspath)).name, []):
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def isolate_window_disk_cache(monkeypatch, tmp_path):
    """Downloaded satellite windows go to a per-test folder, never the real data/cache."""
    from app import providers
    monkeypatch.setattr(providers.DISK_WINDOWS, "folder", tmp_path / "cog_windows")


@pytest.fixture(autouse=True)
def no_worldcover_water_download(monkeypatch):
    """The vegetation answer adds WorldCover water when reachable; unit tests stay offline."""
    monkeypatch.setattr('app.worldcover.water_reference', lambda bbox, size=1920: None)
