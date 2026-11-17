"""Check installed local LLM, real CDSE imagery, local DL, and GeoTIFF upload APIs."""
import argparse
import asyncio
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds


async def check(url, output):
    if output.exists():
        raise FileExistsError("Use a new output path to preserve earlier evidence")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        await _check(url, output)
    except Exception as exc:
        report = json.loads(output.read_text()) if output.exists() else {"observations": []}
        report.update(status="failed", failed_at=datetime.now(timezone.utc).isoformat(), error=type(exc).__name__)
        # Provider bodies and exception messages can contain credentials.
        output.write_text(json.dumps(report, indent=2) + "\n")
        raise


async def _check(url, output):
    output.parent.mkdir(parents=True,exist_ok=True)
    class Observations(list):
        def append(self,item):
            super().append(item)
            output.write_text(json.dumps({"checked_at":datetime.now(timezone.utc).isoformat(),"status":"in_progress","scope":"Real local API and providers; not accuracy validation","observations":self},indent=2)+'\n')
    observations = Observations()
    async with httpx.AsyncClient(base_url=url, timeout=180, trust_env=False) as client:
        async def post(path, body=None, files=None):
            response = await client.post(path, json=body, files=files)
            if response.is_error:
                raise RuntimeError(f"{path}: HTTP {response.status_code}: {response.json().get('detail', 'Request failed')}")
            return response

        for question, mode, index in (
            ("Measure vegetation coverage", "current", "ndvi"),
            ("Compare surface water in 2019 and 2023", "change", "ndwi"),
            ("Analyze infrastructure with SAR radar", "sar", "ndbi"),
            ("Segment land cover with deep learning", "landcover", None),
        ):
            plan = (await post("/api/analysis/plan", {"question": question})).json()
            assert plan["mode"] == mode and (index is None or plan["index"] == index), plan
            if mode == "change":
                assert (plan["before_year"], plan["after_year"]) == (2019, 2023), plan
            observations.append({"check": "local_llm", "question": question, "plan": plan})

        common = dict(west=72.57, south=23.02, east=72.58, north=23.03, date_from="2025-01-01", date_to="2025-03-31", max_cloud_cover=30, width=256, height=256)
        optical = (await post("/api/analysis/question", {**common, "question": "Measure vegetation", "analysis_index": "ndvi"})).json()
        assert optical["scene"]["collection"] == "sentinel-2-l2a"
        observations.append({"check": "optical", "result": optical})
        rgb = None
        for render in ("true_color", "ndvi", "ndwi", "ndbi"):
            image_response = await post("/api/satellite/image", {**common, "scene_id": optical["scene"]["id"], "render": render})
            image = image_response.content
            provenance = json.loads(image_response.headers["X-SatQuery-Provenance"])
            assert provenance["raster_sha256"] == hashlib.sha256(image).hexdigest() and provenance["sources"]
            with MemoryFile(image) as memory, memory.open() as dataset:
                assert dataset.width == dataset.height == 256 and dataset.count == 4
                if render == "true_color":
                    rgb = dataset.read()
            observations.append({"check": f"render_{render}", "sha256": hashlib.sha256(image).hexdigest(), "provenance": provenance})
        change = (await post("/api/analysis/change", {**{key: common[key] for key in ("west", "south", "east", "north", "width", "height")},
                        "before_from": "2019-01-01", "before_to": "2019-03-31", "after_from": "2025-01-01", "after_to": "2025-03-31", "index": "ndwi"})).json()
        assert change["before_scene"]["datetime"] < change["after_scene"]["datetime"]
        observations.append({"check": "change", "result": change})
        sar = (await post("/api/analysis/sar", {**common, "question": "Analyze radar infrastructure", "analysis_index": "ndbi"})).json()
        assert sar["scene"]["collection"] == "sentinel-1-grd"
        radar_image = (await post("/api/satellite/sar-image", {**common, "scene_id": sar["scene"]["id"]})).content
        with MemoryFile(radar_image) as memory, memory.open() as dataset:
            assert dataset.count == 4 and dataset.width == 256
        observations.append({"check": "sar", "result": sar, "image_sha256": hashlib.sha256(radar_image).hexdigest()})
        dl = (await post("/api/analysis/landcover", {**common, "scene_id": optical["scene"]["id"]})).json()
        assert dl["scene"]["id"] == optical["scene"]["id"] and "confidence" not in dl
        assert dl["provenance"]["raster_sha256"] == dl["source_sha256"]
        assert any("validation failed" in item for item in dl["limitations"])
        assert len(dl["classes"]) == 5 and abs(sum(item["fraction"] for item in dl["classes"]) - 1) < 0.001
        observations.append({"check": "satellite_dl", "result": {key: value for key, value in dl.items() if not key.endswith("_png")}})
        with MemoryFile() as memory:
            with memory.open(driver="GTiff", width=256, height=256, count=4, dtype="uint8", crs="EPSG:4326", transform=from_bounds(72.57, 23.02, 72.58, 23.03, 256, 256)) as dataset:
                dataset.write(rgb)
            data = memory.read()
        upload = (await post("/api/uploads/geotiff/analyze", files={"file": ("sentinel-smoke.tif", data, "image/tiff")})).json()
        assert upload["source_sha256"] == hashlib.sha256(data).hexdigest() and upload["scene"] is None
        assert upload["raster"]["crs"] == "EPSG:4326" and "confidence" not in upload
        observations.append({"check": "uploaded_geotiff_dl", "result": {key: value for key, value in upload.items() if not key.endswith("_png")}})
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"checked_at": datetime.now(timezone.utc).isoformat(), "status":"passed", "scope": "Public Ahmedabad AOI; live API smoke checks, not model accuracy", "observations": observations}, indent=2) + "\n")
    print(json.dumps({"checks_passed": len(observations), "output": str(output)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8004")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "backend/validation/live-smoke.json")
    args = parser.parse_args()
    asyncio.run(check(args.url, args.output))
