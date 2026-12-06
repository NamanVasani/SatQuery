"""Checks behind the Hugging Face demo Space (deploy/huggingface)."""
import os
import subprocess
import sys
from pathlib import Path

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


def test_space_dockerfile_drops_heavy_packages_and_uses_space_port():
    dockerfile = (BACKEND.parent / "deploy/huggingface/Dockerfile").read_text()
    assert "torch|onnxruntime|pytest" in dockerfile
    assert "SATQUERY_DEMO=1" in dockerfile
    assert "listen 7860" in (BACKEND.parent / "deploy/huggingface/nginx.conf").read_text()
    readme = (BACKEND.parent / "deploy/huggingface/README.md").read_text()
    assert "sdk: docker" in readme and "app_port: 7860" in readme
