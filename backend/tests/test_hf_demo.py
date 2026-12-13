"""Checks behind the Hugging Face demo Space (deploy/huggingface)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]

PROBE = """
import sys
from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app, base_url="http://127.0.0.1")
assert client.get("/health").json()["demo"] is True
plan = client.post("/api/analysis/plan", json={"question": "Has vegetation decreased since 2019?"})
assert plan.status_code == 200 and plan.headers["X-SatQuery-Demo"] == "1", plan.text
foreign = client.post("/api/analysis/plan", json={"question": "x"}, headers={"Origin": "https://evil.example"})
assert foreign.status_code == 403
# The Space image leaves out torch and onnxruntime; demo mode must not need them.
assert "torch" not in sys.modules and "onnxruntime" not in sys.modules
"""


def test_demo_runs_behind_space_proxy_without_heavy_ml_packages():
    env = {**os.environ, "SATQUERY_DEMO": "1", "CDSE_CLIENT_ID": "", "CDSE_CLIENT_SECRET": ""}
    result = subprocess.run([sys.executable, "-c", PROBE], cwd=BACKEND, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-2000:]


def test_space_dockerfile_ships_models_without_torch_and_uses_space_port():
    dockerfile = (BACKEND.parent / "deploy/huggingface/Dockerfile").read_text()
    # torch is dropped (models run as ONNX/LightGBM); onnxruntime stays for the trained models.
    assert "torch|pytest" in dockerfile and "COPY backend/models backend/models" in dockerfile
    assert "USER_DAILY_ANALYSES=" in dockerfile and "SATQUERY_CACHE_GB=" in dockerfile
    # Demo mode is the fallback when no DATABASE_URL secret is set.
    assert "SATQUERY_DEMO=1" not in dockerfile
    start = (BACKEND.parent / "deploy/huggingface/start.sh").read_text()
    assert 'if [ -n "${DATABASE_URL:-}" ]; then SATQUERY_DEMO=0; else SATQUERY_DEMO=1; fi' in start
    assert "listen 7860" in (BACKEND.parent / "deploy/huggingface/nginx.conf").read_text()
    readme = (BACKEND.parent / "deploy/huggingface/README.md").read_text()
    assert "sdk: docker" in readme and "app_port: 7860" in readme


FULL_PROBE = """
import sys
from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app, base_url="https://127.0.0.1")
assert client.get("/health").json()["demo"] is False
assert client.get("/api/reports").status_code == 401
login = client.post("/api/auth/login", json={"email": "owner@example.com", "password": "Kite-Sunrise-42-Mango"})
assert login.status_code == 200 and login.json()["user"]["is_admin"] is True, login.text
assert "secure" in login.headers["set-cookie"].lower()
assert "torch" not in sys.modules and "onnxruntime" not in sys.modules
"""


@pytest.mark.skipif(not os.environ.get("SATQUERY_TEST_POSTGRES_URL"), reason="SATQUERY_TEST_POSTGRES_URL not set")
def test_full_space_mode_seeds_admin_into_postgres_without_heavy_ml_packages():
    url = os.environ["SATQUERY_TEST_POSTGRES_URL"]
    import psycopg

    with psycopg.connect(url, autocommit=True) as db:
        db.execute("DROP TABLE IF EXISTS report_images, reports, sessions, users CASCADE")
    env = {
        **os.environ,
        "SATQUERY_DEMO": "0",
        "DATABASE_URL": url,
        "SATQUERY_ADMIN_EMAIL": "owner@example.com",
        "SATQUERY_ADMIN_PASSWORD": "Kite-Sunrise-42-Mango",
        "CDSE_CLIENT_ID": "",
        "CDSE_CLIENT_SECRET": "",
    }
    result = subprocess.run([sys.executable, "-c", FULL_PROBE], cwd=BACKEND, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-2000:]
