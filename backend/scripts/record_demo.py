"""Record one real run of each main flow so demo mode can replay it without keys.

Run from backend/ with real CDSE credentials in .env:
    .venv/bin/python scripts/record_demo.py

It calls the app in-process (no port needed) for a small area of Ahmedabad and
writes JSON responses, PNG images and their provenance headers to demo/.
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

OUT = ROOT / "demo"
AREA = {"west": 72.52, "south": 22.98, "east": 72.62, "north": 23.08}
KEEP_HEADERS = ("x-satquery-provenance",)


def save(name, response):
    if response.status_code != 200:
        raise SystemExit(f"{name}: HTTP {response.status_code} {response.text[:300]}")
    headers = {k: v for k, v in response.headers.items() if k.lower() in KEEP_HEADERS}
    if response.headers.get("content-type", "").startswith("image/"):
        (OUT / f"{name}.png").write_bytes(response.content)
        body = None
    else:
        body = response.json()
    manifest[name] = {"headers": headers, "file": f"{name}.png" if body is None else None, "json": body}
    print("recorded", name)
    return body


manifest = {}
OUT.mkdir(exist_ok=True)
client = TestClient(app)
today = date.today()
window = {"date_from": (today - timedelta(days=90)).isoformat(), "date_to": today.isoformat()}
base = {**AREA, **window, "max_cloud_cover": 20}
scenes = save("search", client.post("/api/satellite/search", json=base))
scene_id = scenes[0]["id"]
image = {**base, "width": 512, "height": 512, "scene_id": scene_id}
save("image-current-rgb", client.post("/api/satellite/image", json=image))
for index in ("ndvi", "ndwi", "ndbi"):
    save(f"question-{index}", client.post("/api/analysis/question", json={
        **base, "width": 512, "height": 512, "scene_id": scene_id,
        "question": f"Demo {index}", "analysis_index": index}))
    save(f"image-current-{index}", client.post("/api/satellite/image", json={**image, "render": index}))
before, after = 2019, today.year - 1
for index in ("ndvi", "ndwi", "ndbi"):
    change = save(f"change-{index}", client.post("/api/analysis/change", json={
        **AREA, "before_from": f"{before}-01-01", "before_to": f"{before}-12-31",
        "after_from": f"{after}-01-01", "after_to": f"{after}-12-31", "max_cloud_cover": 20,
        "index": index, "threshold": 0.12, "width": 512, "height": 512}))
    for period, year in (("before", before), ("after", after)):
        body = {**AREA, "date_from": f"{year}-01-01", "date_to": f"{year}-12-31", "max_cloud_cover": 20,
                "width": 512, "height": 512, "scene_id": change[f"{period}_scene"]["id"]}
        if f"image-{period}-rgb" not in manifest:
            save(f"image-{period}-rgb", client.post("/api/satellite/image", json=body))
        save(f"image-{period}-{index}", client.post("/api/satellite/image", json={**body, "render": index}))
sar_body = {**base, "width": 512, "height": 512, "question": "Demo radar", "analysis_index": "ndbi"}
sar = save("sar", client.post("/api/analysis/sar", json=sar_body))
save("sar-image", client.post("/api/satellite/sar-image", json={**sar_body, "scene_id": sar["scene"]["id"]}))
save("landcover", client.post("/api/analysis/landcover", json={**base, "width": 512, "height": 512}))
manifest["_meta"] = {"area": AREA, "place": "Ahmedabad, India (small central area)", "recorded_on": today.isoformat(),
                     "before_year": before, "after_year": after}
(OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
print("done:", len(manifest) - 1, "responses")
