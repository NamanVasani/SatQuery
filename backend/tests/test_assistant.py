import asyncio
import json
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.assistant import QuestionInterpreter, redact_question, requested_index, supported_request
from app.config import Settings
from app.main import app, interpreter_service, request_times
from fastapi.testclient import TestClient


@pytest.mark.parametrize("question", [
    "Predict vegetation coverage tomorrow",
    "What is the probability of flooding next year?",
    "Measure the depth of the river",
    "Is this water safe to drink?",
    "Compare vegetation last year and this year",
    "Measure water quality",
])
def test_unmeasured_quantities_and_future_or_relative_dates_are_rejected_before_llm(question):
    with pytest.raises(HTTPException) as failure:
        supported_request(question)
    assert failure.value.status_code == 422


def test_filters_identifiers_but_preserves_comparison_years():
    settings = Settings(cdse_client_secret=SecretStr("private-satellite-secret"))
    clean, categories = redact_question("Compare water 2019-2023. Contact test@example.com +91 9876543210. API_KEY=sk-synthetic-secret-123456 private-satellite-secret", settings)
    for value in ("test@example.com", "9876543210", "sk-synthetic-secret-123456", "private-satellite-secret"):
        assert value not in clean
    assert "2019-2023" in clean
    assert set(categories) == {"credential", "email", "phone"}


def _fake_ollama(content):
    def reply(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"details":{"format":"gguf"}})
        body = content if isinstance(content, str) else json.dumps(content)
        return httpx.Response(200, json={"done":True,"message":{"content":body}})
    real_client = httpx.AsyncClient
    return patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs))


def test_llm_unsupported_verdict_is_respected():
    with _fake_ollama({"mode":"unsupported","index":"ndbi"}):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(QuestionInterpreter(Settings()).plan("Measure vegetation in this region"))
    assert raised.value.status_code == 422


@pytest.mark.parametrize("content", [
    {"mode":"current","index":"made_up"},
    {"mode":"delete_all_files","index":"ndvi"},
    {"tool":"web_search","query":"vegetation"},
    {"mode":"change","index":"ndwi","before_year":2023,"after_year":2019},
    {"mode":"current","index":"ndvi","url":"https://other.example"},
    "not json at all",
    "",
])
def test_invalid_or_unknown_llm_tool_falls_back_to_rule_plan(content):
    with _fake_ollama(content):
        plan = asyncio.run(QuestionInterpreter(Settings()).plan("Measure vegetation in this region"))
    assert (plan.mode, plan.index, plan.before_year, plan.after_year) == ("current", "ndvi", None, None)
    assert plan.model.startswith("rules (fallback")


def test_invalid_llm_plan_cannot_widen_capabilities():
    # The request itself is still validated: an unsupported question stays 422
    # even if the LLM would have produced garbage.
    with _fake_ollama({"mode":"made_up"}):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(QuestionInterpreter(Settings()).plan("Count the cars in this city"))
    assert raised.value.status_code == 422


@pytest.mark.parametrize("question,expected", [
    ("Compare water from 2019 to 2023", ("change", "ndwi", 2019, 2023)),
    ("How green is this area?", ("current", "ndvi", None, None)),
    ("How much of this city is built up?", ("current", "ndbi", None, None)),
    ("Show radar backscatter for the lake", ("sar", "ndwi", None, None)),
    ("Run land cover segmentation", ("landcover", "ndvi", None, None)),
])
def test_rules_planner_needs_no_llm(question, expected):
    def reply(request):
        raise AssertionError("rules planner must not call the LLM")
    real_client = httpx.AsyncClient
    with patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs)):
        plan = asyncio.run(QuestionInterpreter(Settings(planner="rules")).plan(question))
    assert (plan.mode, plan.index, plan.before_year, plan.after_year) == expected
    assert plan.model == "rules"


def test_auto_planner_falls_back_when_ollama_is_down_but_not_for_cloud_models():
    def down(request):
        raise httpx.ConnectError("refused")
    real_client = httpx.AsyncClient
    with patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(down), **kwargs)):
        plan = asyncio.run(QuestionInterpreter(Settings(planner="auto")).plan("Measure tree canopy"))
    assert (plan.mode, plan.index, plan.model) == ("current", "ndvi", "rules")

    def cloud(request):
        return httpx.Response(200, json={"remote_host":"https://cloud.example", "details":{"format":"gguf"}})
    with patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(cloud), **kwargs)):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(QuestionInterpreter(Settings(planner="auto")).plan("Measure tree canopy"))
    assert raised.value.status_code == 503


def test_local_plan_redacts_before_sending_and_keeps_requested_years():
    def reply(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"details":{"format":"gguf"}})
        assert str(request.url) == "http://127.0.0.1:11434/api/chat"
        body = json.loads(request.content)
        assert body["stream"] is False
        assert body["format"]["additionalProperties"] is False
        assert body["options"]["temperature"] == 0
        assert "test@example.com" not in body["messages"][1]["content"]
        assert "imagery" not in body and "bbox" not in body
        return httpx.Response(200, json={"done":True,"message":{"content":json.dumps({"mode":"change","index":"ndwi","before_year":2019,"after_year":2023})}})
    real_client = httpx.AsyncClient
    with patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs)):
        plan = asyncio.run(QuestionInterpreter(Settings()).plan("Compare water from 2019 to 2023. test@example.com"))
    assert (plan.mode, plan.index, plan.before_year, plan.after_year) == ("change", "ndwi", 2019, 2023)
    assert plan.privacy.processed_locally is True
    assert plan.privacy.redacted_categories == ["email"]


def test_runtime_failure_is_actionable_and_does_not_leak_response():
    def reply(request):
        return httpx.Response(500, text="private-provider-error")
    real_client = httpx.AsyncClient
    with patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs)):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(QuestionInterpreter(Settings()).plan("Measure tree canopy"))
    assert raised.value.status_code == 503
    assert "private-provider-error" not in raised.value.detail


def test_cloud_model_is_blocked_before_question_is_sent():
    paths = []
    def reply(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"remote_host":"https://cloud.example", "details":{"format":"gguf"}})
    real_client = httpx.AsyncClient
    with patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs)):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(QuestionInterpreter(Settings()).plan("Measure vegetation in this area"))
    assert raised.value.status_code == 503
    assert paths == ["/api/show"]


def test_planner_endpoint_has_no_satellite_side_effects():
    from app.assistant import QuestionPlan, PrivacyResult
    class FakeInterpreter:
        async def plan(self, question):
            return QuestionPlan(mode="change", index="ndwi", before_year=2019, after_year=2023,
                                model="local-test", privacy=PrivacyResult())
    request_times.clear()
    app.dependency_overrides[interpreter_service] = lambda: FakeInterpreter()
    try:
        response = TestClient(app).post("/api/analysis/plan", json={"question":"Compare water in 2019 and 2023"})
        assert response.status_code == 200
        assert response.json()["model"] == "local-test"
        assert response.json()["privacy"]["processed_locally"] is True
    finally:
        app.dependency_overrides.pop(interpreter_service, None)


def test_landcover_plan_is_allowlisted_and_cannot_attach_comparison_years():
    from app.assistant import ToolPlan
    from pydantic import ValidationError
    assert ToolPlan(mode="landcover", index="ndbi").mode == "landcover"
    with pytest.raises(ValidationError):
        ToolPlan(mode="landcover", index="ndbi", before_year=2019)


@pytest.mark.parametrize(("question", "mode", "years"), [
    ("How green is Ahmedabad?", "current", []),
    ("Has water coverage changed near this city between 2020 and 2024?", "change", [2020, 2024]),
    ("What does the radar show in this area?", "sar", []),
    ("Is this area becoming more built up?", "change", []),
])
def test_plain_language_questions(question, mode, years):
    assert supported_request(question) == (mode, years)


@pytest.mark.parametrize(("question", "index"), [
    ("How green is Ahmedabad?", "ndvi"),
    ("Has water coverage changed near this city between 2020 and 2024?", "ndwi"),
    ("Is this area becoming more built up?", "ndbi"),
    ("Show vegetation changes here since 2019", "ndvi"),
])
def test_plain_language_measurement_is_grounded(question, index):
    assert requested_index(question) == index


def test_conflicting_measurements_require_separate_questions():
    with pytest.raises(HTTPException) as failure:
        requested_index("Compare water and vegetation between 2020 and 2024")
    assert failure.value.status_code == 422


def test_llm_cannot_swap_requested_measurement():
    def reply(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"details": {"format": "gguf"}})
        return httpx.Response(200, json={"done": True, "message": {"content": json.dumps({"mode": "current", "index": "ndvi"})}})
    real_client = httpx.AsyncClient
    with patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs)):
        plan = asyncio.run(QuestionInterpreter(Settings()).plan("How much water is near Ahmedabad?"))
    assert plan.index == "ndwi"


def test_followup_inherits_measurement_without_overriding_explicit_topic():
    def reply(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"details": {"format": "gguf"}})
        return httpx.Response(200, json={"done": True, "message": {"content": json.dumps({"mode": "current", "index": "ndbi"})}})
    real_client = httpx.AsyncClient
    with patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(reply), **kwargs)):
        interpreter = QuestionInterpreter(Settings())
        plan = asyncio.run(interpreter.plan("Compare this area between 2020 and 2024", context_index="ndvi"))
        assert (plan.mode, plan.index, plan.before_year, plan.after_year) == ("change", "ndvi", 2020, 2024)
        plan = asyncio.run(interpreter.plan("And what about water?", context_index="ndvi"))
        assert plan.index == "ndwi"
