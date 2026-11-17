"""Repeatable local latency benchmark; simulated provider waits are not live API timings."""
import argparse
import asyncio
import hashlib
import json
import platform
import resource
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import main
from app.landcover import MODEL_SHA256, analyze_rgb, model_session, predict_labels
from app.models import ProcessingProvenance, Scene


class DelayedProvider:
    async def search(self, request):
        await asyncio.sleep(0.04)
        return [Scene(id=str(request.date_from.year), datetime=datetime(request.date_from.year, 2, 2, tzinfo=timezone.utc),
                      cloud_cover=5, bbox=request.bbox)]

    async def index_data(self, request, scene, index):
        await asyncio.sleep(0.04)
        data = np.full((256, 256), 0.2 if request.date_from.year == 2017 else 0.5, dtype="float32")
        provenance = ProcessingProvenance(collection="sentinel-2-l2a", time_from=scene.datetime,
            time_to=scene.datetime, mosaicking_order="benchmark fixture", sources=[], raster_sha256="a"*64)
        return data, np.ones_like(data, dtype=bool), provenance


def summarize(values):
    return {"median_ms": round(statistics.median(values)*1000, 3),
            "p95_ms": round(float(np.percentile(values, 95))*1000, 3), "runs": len(values)}


async def benchmark(iterations):
    request = dict(west=1, south=1, east=1.1, north=1.1, before_from="2017-01-01", before_to="2017-12-31",
                   after_from="2025-01-01", after_to="2025-12-31", index="ndvi", width=256, height=256)
    original_overrides = main.app.dependency_overrides.copy()
    main.app.dependency_overrides[main.service] = lambda: DelayedProvider()
    elapsed, results = [], []
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://127.0.0.1:8004") as client:
            for _ in range(iterations):
                main.request_times.clear()
                start = time.perf_counter()
                response = await client.post("/api/analysis/change", json=request)
                elapsed.append(time.perf_counter()-start)
                assert response.status_code == 200, response.text
                payload = response.json()
                assert payload["gain_fraction"] == 1 and payload["mean_delta"] == 0.3
                results.append(payload)
        assert all(item == results[0] for item in results)
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(original_overrides)
    report = {"change_api_simulated_provider": summarize(elapsed),
              "provider_fixture": "Four independent I/O operations, each 40 ms; ASGI endpoint including response validation",
              "change_response_sha256": hashlib.sha256(json.dumps(results[0], sort_keys=True).encode()).hexdigest()}

    # Deterministic RGB tests inference latency and integration, not classification accuracy.
    rgb = np.random.default_rng(42).integers(0, 256, (3, 512, 512), dtype="uint8")
    model_session.cache_clear()
    start = time.perf_counter()
    first = predict_labels(rgb)
    report["model_cold_ms"] = round((time.perf_counter()-start)*1000, 3)
    elapsed = []
    cpu_start = time.process_time()
    for _ in range(iterations):
        start = time.perf_counter()
        assert np.array_equal(predict_labels(rgb), first)
        elapsed.append(time.perf_counter()-start)
    report["real_onnx_warm_inference"] = summarize(elapsed)
    report["inference_cpu_ms_total"] = round((time.process_time()-cpu_start)*1000, 3)
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=512, height=512, count=3, dtype="uint8", crs="EPSG:4326",
                         transform=from_bounds(1, 1, 1.1, 1.1, 512, 512)) as ds:
            ds.write(rgb)
        data = memory.read()
    start = time.perf_counter()
    standalone = analyze_rgb(data)
    report["real_full_raster_analysis_ms"] = round((time.perf_counter()-start)*1000, 3)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://127.0.0.1:8004") as client:
        main.request_times.clear()
        start = time.perf_counter()
        response = await client.post("/api/uploads/geotiff/analyze", files={"file": ("benchmark.tif", data, "image/tiff")})
        report["real_upload_api_ms"] = round((time.perf_counter()-start)*1000, 3)
        assert response.status_code == 200, response.text
        integrated = response.json()
        for key in ("classes", "valid_fraction", "source_sha256", "model_sha256", "mask_png"):
            assert integrated[key] == standalone[key], key
    report["standalone_api_parity"] = True
    report["model_sha256"] = MODEL_SHA256
    report["peak_process_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss /
        (1024**2 if sys.platform == "darwin" else 1024), 2)
    report["environment"] = {"python": platform.python_version(), "machine": platform.machine(), "platform": sys.platform}
    report["scope"] = "Synthetic input for speed/parity only; real local ONNX weights; no accuracy or live-provider claim"
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=7)
    args = parser.parse_args()
    if args.iterations < 2:
        parser.error("Use at least two iterations")
    result = asyncio.run(benchmark(args.iterations))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2)+"\n")
    print(json.dumps(result, indent=2))
