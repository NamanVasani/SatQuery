import asyncio
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.assistant import redact_question
from app.config import Settings
from app.infrastructure import InfrastructureClient
from app.models import InfrastructureFeaturesRequest

REQUEST = InfrastructureFeaturesRequest(west=72.55, south=23.02, east=72.58, north=23.05)


def test_separate_local_api_key_file_is_loaded_after_main_env(tmp_path):
    (tmp_path / ".env").write_text("LLM_MODEL=fixture-model\nOHSOME_API_KEY=old-value\n")
    (tmp_path / "API_KEY.env").write_text("OHSOME_API_KEY=new-value\nOVERPASS_API_KEY=map-value\n")
    settings = Settings(_env_file=(tmp_path / ".env", tmp_path / "API_KEY.env"))
    assert settings.llm_model == "fixture-model"
    assert settings.ohsome_api_key.get_secret_value() == "new-value"
    assert settings.overpass_api_key.get_secret_value() == "map-value"


def test_medical_buildings_and_complexes_keep_details_and_correct_category():
    elements = [
        {"type": "way", "id": 1, "tags": {"name": "Public hospital", "building": "hospital", "amenity": "hospital", "beds": "100", "wheelchair": "yes", "addr:street": "Hospital Road"},
         "geometry": [{"lon": 72.56, "lat": 23.03}, {"lon": 72.561, "lat": 23.03}, {"lon": 72.561, "lat": 23.031}, {"lon": 72.56, "lat": 23.03}]},
        {"type": "node", "id": 2, "lat": 23.032, "lon": 72.562, "tags": {"name": "Clinic", "healthcare": "clinic", "opening_hours": "Mo-Fr 09:00-17:00", "contact:phone": "+91 0000000000"}},
        {"type": "relation", "id": 3, "center": {"lat": 23.034, "lon": 72.564}, "tags": {"name": "Hospital complex", "healthcare": "hospital"}},
        {"type": "way", "id": 4, "tags": {"building": "yes", "shop": "bakery"},
         "geometry": [{"lon": 72.56, "lat": 23.03}, {"lon": 72.561, "lat": 23.03}, {"lon": 72.561, "lat": 23.031}, {"lon": 72.56, "lat": 23.03}]},
    ]
    calls = []
    def reply(request):
        calls.append(request)
        assert b"healthcare" in request.content and b"nwr" in request.content
        assert b"maxsize%3A33554432" in request.content and b"out+body+geom" in request.content
        assert b"out+tags+center+geom" not in request.content
        return httpx.Response(200, json={"elements": elements})
    real_client = httpx.AsyncClient
    client = InfrastructureClient()
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs)):
        result = asyncio.run(client.features(REQUEST))
        assert asyncio.run(client.features(REQUEST)) == result
    assert len(calls) == 1
    assert [feature["properties"]["category"] for feature in result.features] == ["hospital", "healthcare", "hospital", "shop"]
    assert result.features[0]["geometry"]["type"] == "Polygon"
    assert result.features[0]["properties"]["beds"] == "100"
    assert result.features[0]["properties"]["addr:street"] == "Hospital Road"
    assert result.features[1]["properties"]["opening_hours"] == "Mo-Fr 09:00-17:00"
    assert result.features[2]["geometry"]["type"] == "Point"
    assert result.features[2]["properties"]["mapped_as"] == "Complex centre point"
    assert result.feature_count == 4 and not result.truncated


@pytest.mark.parametrize("payload", [{"elements": [], "remark": "runtime timeout"}, {"other": []}, ["wrong shape"], {"elements": [], "osm3s": None},
    {"elements": [None]},
    {"elements": [{"type": "node", "id": 1, "lat": 23, "lon": 72, "tags": None}]},
    {"elements": [{"type": "node", "id": 1, "lat": 123, "lon": 72}]},
    {"elements": [{"type": "way", "id": 1, "geometry": [{"lat": 23}, {"lat": 24}]}]},
    {"elements": [{"type": "relation", "id": 1, "center": {"lat": "bad", "lon": 72}}]}])
def test_incomplete_provider_results_are_not_reported_as_empty_maps(payload):
    real_client = httpx.AsyncClient
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)), **kwargs)):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(InfrastructureClient().features(REQUEST))
    assert raised.value.status_code == 502


@pytest.mark.parametrize("failure", ["status", "timeout", "invalid", "incomplete"])
def test_primary_failure_uses_one_backup_and_reports_real_data_timestamp(failure):
    calls = []
    def reply(request):
        calls.append(str(request.url))
        if len(calls) == 1:
            if failure == "timeout": raise httpx.ReadTimeout("provider timeout", request=request)
            if failure == "status": return httpx.Response(503)
            if failure == "invalid": return httpx.Response(200, text="not JSON")
            return httpx.Response(200, json={"elements": [], "remark": "runtime timeout"})
        return httpx.Response(200, json={"elements": [], "osm3s": {"timestamp_osm_base": "2026-10-13T12:00:00Z"}})
    real_client = httpx.AsyncClient
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs)):
        result = asyncio.run(InfrastructureClient().features(REQUEST))
    assert calls == ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
    assert result.provider_url == calls[1]
    assert result.source_updated_at == "2026-10-13T12:00:00Z"


def test_both_providers_fail_without_infinite_retries_or_fake_empty_results():
    calls = []
    def reply(request):
        calls.append(request)
        return httpx.Response(503)
    real_client = httpx.AsyncClient
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs)):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(InfrastructureClient().features(REQUEST))
    assert raised.value.status_code == 502
    assert len(calls) == 2


def test_optional_overpass_ch_keyed_fallback_is_fixed_and_never_returned_to_browser():
    key = "private-overpass-key"
    calls = []
    def reply(request):
        calls.append(request)
        assert request.url.host == "api.overpass.ch"
        assert request.url.path == "/v1/interpreter"
        assert request.headers["x-api-key"] == key
        assert request.headers["accept-encoding"] == "identity"
        assert key not in str(request.url)
        assert request.headers["user-agent"].startswith("SatQuery-AI/")
        return httpx.Response(200, json={"elements": [], "osm3s": {"timestamp_osm_base": "2026-11-06T11:10:52Z"}})
    real = httpx.AsyncClient
    client = InfrastructureClient(Settings(_env_file=None, overpass_api_key=SecretStr(key)))
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kwargs: real(transport=httpx.MockTransport(reply), **kwargs)):
        result = asyncio.run(client.features(REQUEST))
    assert len(calls) == 1
    assert result.provider_url == "https://overpass.ch/"
    assert key not in result.model_dump_json()
    clean, categories = redact_question(f"Find clinics. {key}", client.settings)
    assert key not in clean and "credential" in categories
    assert key not in " ".join(client._provider_after)


def test_overpass_ch_quota_failure_falls_back_without_leaking_key(caplog):
    key = "private-overpass-key"
    calls = []
    def reply(request):
        calls.append(request)
        if "api.overpass.ch" in request.url.host:
            return httpx.Response(429, headers={"Retry-After": "60"}, text=key)
        return httpx.Response(200, json={"elements": [], "osm3s": {"timestamp_osm_base": "2026-11-06T11:10:52Z"}})
    real = httpx.AsyncClient
    client = InfrastructureClient(Settings(_env_file=None, overpass_api_key=SecretStr(key)))
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kwargs: real(transport=httpx.MockTransport(reply), **kwargs)):
        result = asyncio.run(client.features(REQUEST))
    assert len(calls) == 2
    assert result.provider_url == "https://overpass-api.de/api/interpreter"
    assert key not in result.model_dump_json()
    assert list(client._provider_after) == ["overpass-ch-keyed"]
    assert "overpass-ch-keyed failed (http_429, encoding=identity)" in caplog.text
    assert key not in caplog.text
