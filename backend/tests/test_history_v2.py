import asyncio
import json
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.assistant import redact_question
from app.config import Settings
from app.infrastructure import InfrastructureClient, OHSOME_V2_URL
from app.models import InfrastructureHistoryRequest


def request(end=2021):
    return InfrastructureHistoryRequest(west=1, south=1, east=1.1, north=1.1, year_from=2020, year_to=end)


def client():
    return InfrastructureClient(Settings(_env_file=None, ohsome_api_key=SecretStr("private-history-key")))


@pytest.mark.parametrize("end", [2020, 2021])
def test_v2_uses_fixed_provider_secret_header_and_complete_columnar_series(end):
    calls = []
    def reply(req):
        calls.append(req)
        assert str(req.url).startswith(OHSOME_V2_URL + "/stats/features/")
        assert req.headers["Authorization"] == "private-history-key"
        assert b"private-history-key" not in req.content
        body = json.loads(req.content)
        assert body["aoi"] == request(end).bbox and body["clip"] is True
        assert body["time"] == ("2020-01-01" if end == 2020 else {"start": "2020-01-01", "end": "2021-01-01", "interval": "P1Y"})
        return httpx.Response(200, json={"result": {"timestamp": [f"{y}-01-01T00:00:00Z" for y in range(2020, end + 1)], "value": [0] * (end - 2019)}})
    real = httpx.AsyncClient
    service = client()
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kw: real(transport=httpx.MockTransport(reply), **kw)):
        result = asyncio.run(service.history(request(end)))
        assert asyncio.run(service.history(request(end))) == result
    assert len(calls) == 5 and len(result.records) == end - 2019
    assert result.records[0].building_count == 0
    assert result.provider_url == OHSOME_V2_URL and result.retrieved_at
    assert "private-history-key" not in result.model_dump_json()


@pytest.mark.parametrize("result", [
    {"timestamp": ["2020-01-01T00:00:00Z"], "value": [0, 1]},
    {"timestamp": ["2020-01-01T00:00:00Z"], "value": [0]},
    {"timestamp": ["2020-01-01T00:00:00Z"] * 2, "value": [0, 0]},
    {"timestamp": "2020-01-01T00:00:00Z", "value": [0]},
])
def test_v2_incomplete_or_malformed_series_is_not_zero_filled(result):
    real = httpx.AsyncClient
    service = client()
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kw: real(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"result": result})), **kw)):
        with pytest.raises(HTTPException) as error:
            asyncio.run(service.history(request()))
    assert error.value.status_code == 502 and not service._cache


@pytest.mark.parametrize("status", [401, 403, 429])
def test_v2_credentials_or_quota_failure_has_no_legacy_retry(status):
    calls = []
    def reply(req):
        calls.append(req)
        return httpx.Response(status, text="private-history-key must never be echoed")
    real = httpx.AsyncClient
    with patch("app.infrastructure.httpx.AsyncClient", side_effect=lambda **kw: real(transport=httpx.MockTransport(reply), **kw)):
        with pytest.raises(HTTPException) as error:
            asyncio.run(client().history(request()))
    assert error.value.status_code in (502, 503)
    assert "private-history-key" not in error.value.detail
    assert all(str(req.url).startswith(OHSOME_V2_URL) for req in calls)


def test_configured_history_key_is_redacted_before_local_planning():
    clean, categories = redact_question("Measure water private-history-key", client().settings)
    assert "private-history-key" not in clean and "credential" in categories
