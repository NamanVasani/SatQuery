import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_smoke


@pytest.mark.parametrize("partial", [False, True])
def test_failed_smoke_preserves_completed_checks_without_exception_secrets(tmp_path, monkeypatch, partial):
    output = tmp_path / "smoke.json"

    async def fail(url, path):
        if partial:
            path.write_text(json.dumps({"status": "in_progress", "observations": [{"check": "planner"}]}))
        raise RuntimeError("secret-provider-token")

    monkeypatch.setattr(live_smoke, "_check", fail)
    with pytest.raises(RuntimeError):
        asyncio.run(live_smoke.check("http://localhost", output))
    report = json.loads(output.read_text())
    assert report["status"] == "failed"
    assert report["observations"] == ([{"check": "planner"}] if partial else [])
    assert "secret-provider-token" not in output.read_text()
    saved = output.read_bytes()
    with pytest.raises(FileExistsError):
        asyncio.run(live_smoke.check("http://localhost", output))
    assert output.read_bytes() == saved
