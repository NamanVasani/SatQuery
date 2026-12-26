"""Online-deploy limits: per-person daily analyses and the shared cache disk budget."""

import os
import time

from fastapi.testclient import TestClient

from app import cache_limits, main
from app.config import get_settings

BODY = {"west": 72.5, "south": 22.9, "east": 72.7, "north": 23.1, "date_from": "2099-01-01",
        "date_to": "2099-02-01", "question": "Picked card", "question_id": "vegetation"}


def test_daily_analysis_limit(monkeypatch):
    async def quick(client, body):
        return {"ok": True}

    monkeypatch.setattr("app.farm_flood_routes.run_flood_check", quick)
    good = {"west": 90.35, "south": 23.75, "east": 90.4, "north": 23.8}
    monkeypatch.setattr(get_settings(), "user_daily_analyses", 2)
    main.user_daily_counts.clear()
    main.user_request_times.clear()
    client = TestClient(main.app)
    # A refused request (dates in the future) does not use up the day.
    assert [client.post("/api/analysis/question", json=BODY).status_code for _ in range(3)] == [422] * 3
    codes = [client.post("/api/analysis/flood-check", json=good).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    main.user_daily_counts.clear()


def test_daily_limit_off_by_default():
    assert get_settings().user_daily_analyses == 0


def test_cache_trim_removes_oldest_first(tmp_path):
    for index, name in enumerate(["old", "mid", "new"]):
        path = tmp_path / "cache" / f"{name}.bin"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"x" * 1000)
        stamp = time.time() - 100 + index * 10
        os.utime(path, (stamp, stamp))
    freed = cache_limits.trim(2000, folders=(tmp_path / "cache",))
    assert freed == 1000
    assert sorted(p.name for p in (tmp_path / "cache").iterdir()) == ["mid.bin", "new.bin"]


def test_cache_budget_off_does_nothing():
    cache_limits.start(0)  # must return without starting a thread


def test_ai_query_without_ollama_uses_word_rules():
    import asyncio

    import httpx
    import pytest
    from fastapi import HTTPException

    from app.assistant import QuestionInterpreter

    def down(request):
        raise httpx.ConnectError("refused")

    interpreter = QuestionInterpreter(get_settings())
    real_client = httpx.AsyncClient
    try:
        httpx.AsyncClient = lambda *a, **k: real_client(*a, **{**k, "transport": httpx.MockTransport(down)})
        plan = asyncio.run(interpreter.plan("How has vegetation changed since 2020?"))
        assert plan.mode == "change" and plan.index == "ndvi" and plan.model == "rules (no LLM)"
        with pytest.raises(HTTPException) as refused:
            asyncio.run(interpreter.plan("Tell me about this area"))
        assert refused.value.status_code == 422
    finally:
        httpx.AsyncClient = real_client
