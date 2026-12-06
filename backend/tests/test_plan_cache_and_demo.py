"""Planner caching and the key-free demo replay."""
import asyncio
import json
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app import demo
from app.assistant import QuestionInterpreter
from app.config import Settings


def _mock_ollama(calls):
    def reply(request):
        calls.append(request.url.path)
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"details": {"format": "gguf"}})
        return httpx.Response(200, json={"done": True, "message": {"content": json.dumps({"mode": "current", "index": "ndvi"})}})
    real = httpx.AsyncClient
    return patch("app.assistant.httpx.AsyncClient", side_effect=lambda **kw: real(transport=httpx.MockTransport(reply), **kw))


def test_repeated_question_reuses_plan_without_calling_llm_again():
    calls = []
    with _mock_ollama(calls):
        interpreter = QuestionInterpreter(Settings(_env_file=None))
        first = asyncio.run(interpreter.plan("How green is this area right now?"))
        second = asyncio.run(interpreter.plan("How green is this area right now?"))
    assert first == second
    assert calls == ["/api/show", "/api/chat"]


def test_model_check_is_reused_for_different_questions():
    calls = []
    with _mock_ollama(calls):
        interpreter = QuestionInterpreter(Settings(_env_file=None))
        asyncio.run(interpreter.plan("How green is this area right now?"))
        plan = asyncio.run(interpreter.plan("How much water is in this lake?"))
    assert calls == ["/api/show", "/api/chat", "/api/chat"]
    assert plan.index == "ndwi"  # grounding still applies to fresh plans


def test_unsupported_questions_are_still_rejected_before_any_llm_call():
    calls = []
    with _mock_ollama(calls), pytest.raises(Exception) as raised:
        asyncio.run(QuestionInterpreter(Settings(_env_file=None)).plan("How many cars are parked here?"))
    assert getattr(raised.value, "status_code", None) == 422 and calls == []


@pytest.mark.parametrize("question,expected", [
    ("How green is this area right now?", ("current", "ndvi")),
    ("Compare water between 2020 and 2024", ("change", "ndwi")),
    ("Is this area heavily urbanized?", ("current", "ndbi")),
    ("Analyze infrastructure with SAR radar", ("sar", "ndbi")),
    ("Segment land cover with deep learning", ("landcover", "ndvi")),
])
def test_demo_plan_answers_every_suggested_question_without_llm(question, expected):
    plan = demo.demo_plan(question)
    assert (plan["mode"], plan["index"]) == expected
    assert "demo" in plan["model"]


@pytest.fixture
def demo_client(monkeypatch):
    from app import main
    monkeypatch.setattr(main.settings, "satquery_demo", True)
    return TestClient(main.app)


def test_demo_mode_replays_labelled_recorded_results(demo_client):
    health = demo_client.get("/health").json()
    assert health["demo"] is True
    plan = demo_client.post("/api/analysis/plan", json={"question": "How green is this area right now?"})
    assert plan.status_code == 200 and plan.headers["X-SatQuery-Demo"] == "1"
    scenes = demo_client.post("/api/satellite/search", json={}).json()
    analysis = demo_client.post("/api/analysis/question", json={"analysis_index": "ndwi", "scene_id": scenes[0]["id"]})
    assert analysis.status_code == 200 and analysis.json()["statistics"]["index"] == "ndwi"
    image = demo_client.post("/api/satellite/image", json={"scene_id": scenes[0]["id"], "render": "ndvi"})
    assert image.headers["content-type"] == "image/png" and image.content.startswith(b"\x89PNG")
    assert image.headers["X-SatQuery-Demo"] == "1" and "nosniff" in image.headers["X-Content-Type-Options"]


def test_demo_change_images_follow_recorded_scenes(demo_client):
    change = demo_client.post("/api/analysis/change", json={"index": "ndbi"}).json()
    before = demo_client.post("/api/satellite/image", json={"scene_id": change["before_scene"]["id"]})
    after = demo_client.post("/api/satellite/image", json={"scene_id": change["after_scene"]["id"]})
    assert before.status_code == after.status_code == 200 and before.content != after.content


def test_demo_replies_carry_cors_header_for_the_browser_frontend(demo_client):
    from app import main

    origin = main.settings.origins[0]
    plan = demo_client.post(
        "/api/analysis/plan", json={"question": "How green is this area right now?"}, headers={"Origin": origin}
    )
    assert plan.status_code == 200 and plan.headers["Access-Control-Allow-Origin"] == origin
    image = demo_client.post("/api/satellite/image", json={}, headers={"Origin": origin})
    assert "X-SatQuery-Provenance" in image.headers["Access-Control-Expose-Headers"]
    other = demo_client.post("/api/analysis/plan", json={"question": "How green?"}, headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in other.headers


def test_demo_rejects_unsupported_questions_like_live_mode(demo_client):
    response = demo_client.post("/api/analysis/plan", json={"question": "How many people live here?"})
    assert response.status_code == 422


def test_demo_off_by_default():
    assert Settings(_env_file=None).satquery_demo is False


@pytest.mark.parametrize("question", ["How deep is the lake?", "Is the river getting deeper?"])
def test_depth_questions_are_rejected(question):
    from fastapi import HTTPException
    from app.assistant import supported_request
    with pytest.raises(HTTPException) as raised:
        supported_request(question)
    assert raised.value.status_code == 422


def test_deep_learning_is_not_mistaken_for_depth():
    from app.assistant import supported_request
    assert supported_request("Segment land cover with deep learning")[0] == "landcover"


def test_offline_planner_benchmark_stays_above_floor():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
    import eval_planner
    summary = asyncio.run(eval_planner.main(live=False, write=False))
    assert summary["accuracy"] >= 0.95


def test_year_upper_bound_follows_the_clock_not_import_time(monkeypatch):
    """A server started in December must accept the new year after New Year."""
    import datetime as real_datetime
    from app import assistant

    class NextYear(real_datetime.date):
        @classmethod
        def today(cls):
            return real_datetime.date(real_datetime.date.today().year + 1, 1, 2)

    next_year = NextYear.today().year
    with pytest.raises(ValueError):
        assistant.ToolPlan(mode="change", index="ndvi", before_year=2019, after_year=next_year)
    monkeypatch.setattr(assistant, "date", NextYear)
    plan = assistant.ToolPlan(mode="change", index="ndvi", before_year=2019, after_year=next_year)
    assert plan.after_year == next_year


def test_schema_sent_to_ollama_caps_years_at_this_year():
    from datetime import date
    from app.assistant import plan_schema

    schema = plan_schema()
    for name in ("before_year", "after_year"):
        maxima = [o.get("maximum") for o in schema["properties"][name]["anyOf"] if o.get("type") == "integer"]
        assert maxima == [date.today().year]



def test_demo_never_calls_live_providers_for_unrecorded_features(demo_client):
    for path in ("/api/analysis/optical-sar", "/api/analysis/scene-question", "/api/infrastructure/history"):
        response = demo_client.post(path, json={})
        assert response.status_code == 503
        assert response.headers["X-SatQuery-Demo"] == "1"
        assert "Demo mode" in response.json()["detail"]


def test_counting_in_other_words_and_bare_ground_are_refused():
    import pytest
    from fastapi import HTTPException
    from app.assistant import supported_request
    for question in (
        "How many buildings were added since 2019?",
        "Is the number of buildings equal to the number of roads?",
        "Are there more orchards than commercial buildings?",
        "Did the areas of non-vegetated ground surface increase since 2020?",
    ):
        with pytest.raises(HTTPException):
            supported_request(question)


def test_common_vegetation_words_are_grounded_to_ndvi():
    from app.assistant import requested_index, supported_request
    for question in ("Is there a farmland?", "How much cropland is visible?", "Is the grass healthy here?"):
        assert supported_request(question)[0] == "current"
        assert requested_index(question) == "ndvi"
    assert supported_request("Is the crop greener than in 2019 and 2024?")[0] == "change"


def test_large_benchmark_stays_above_floor():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
    import eval_planner
    summary = asyncio.run(eval_planner.main(live=False, write=False, dataset="benchmark"))
    assert summary["questions"] >= 200
    assert summary["by_split"]["holdout"]["accuracy"] >= 0.85
