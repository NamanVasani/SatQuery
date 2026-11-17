"""Bounded live SLO: two simultaneous users, no failures, p95 <=60s per API/image.

This is a small local acceptance workload, not a production capacity claim.
"""
import asyncio
import json
import resource
from pathlib import Path
from time import perf_counter

import httpx
import numpy as np


async def main():
    output = Path("qa-output/live-mixed-performance-public-qualified.json")
    rows = []
    body = dict(west=72.57, south=23.02, east=72.58, north=23.03, date_from="2025-01-01", date_to="2025-03-31", max_cloud_cover=30,
                question="Measure vegetation", analysis_index="ndvi")
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8004", timeout=150, trust_env=False) as client:
        async def user(number):
            started = perf_counter()
            row = {"user_run":number}
            mode = ("optical", "sar", "landcover", "vqa", "caption", "change_vqa")[number % 6]
            path = {"optical":"/api/analysis/question", "sar":"/api/analysis/sar", "landcover":"/api/analysis/landcover", "vqa":"/api/analysis/scene-question", "caption":"/api/analysis/scene-question", "change_vqa":"/api/uploads/geotiff/change"}[mode]
            if mode=="change_vqa":
                root=Path("qa-output/live-specialists-public-qualified")
                response=await client.post(path, data={"question":"Have the regions of buildings changed?"}, files={role:(f"{role}.tif",(root/f"{role}.tif").read_bytes(),"image/tiff") for role in ("before","after")})
            else:
                question="Describe this scene" if mode=="caption" else "Is there a water area?"
                response = await client.post(path, json={**body,"question":question} if mode in ("vqa","caption") else body)
            response.raise_for_status()
            row["mode"] = mode
            row["numerical_processing_calls"] = int(response.headers["X-SatQuery-Processing-Requests"])
            row["numerical_auth_retries"] = int(response.headers["X-SatQuery-Auth-Retries"])
            row["backend_peak_rss_mib"] = float(response.headers["X-SatQuery-Peak-RSS-MiB"])
            row["numerical_seconds"] = perf_counter()-started
            result = response.json()
            if mode=="caption":assert result.get("caption_hypothesis") and not result.get("caption_error")
            if mode=="change_vqa":assert result.get("change_predicted_label") is not None and not result.get("change_vqa_error")
            image_started = perf_counter()
            if mode in ("optical","sar"):
                response = await client.post("/api/satellite/sar-image" if mode == "sar" else "/api/satellite/image", json={**body, "scene_id":result["scene"]["id"]})
                response.raise_for_status()
                row["image_processing_calls"] = int(response.headers["X-SatQuery-Processing-Requests"])
                row["image_auth_retries"] = int(response.headers["X-SatQuery-Auth-Retries"])
            else:
                row["image_processing_calls"] = 0
                row["image_auth_retries"] = 0
            row["api_calls"] = 2 if mode in ("optical","sar") else 1
            row["image_seconds"] = perf_counter()-image_started
            row["total_seconds"] = perf_counter()-started
            row["status"] = "passed"
            rows.append(row)
        try:
            for number in range(6):
                await user(number)
            for number in range(6, 18, 2):
                await asyncio.gather(user(number), user(number+1))
        except Exception as exc:
            rows.append({"status":"failed", "error_type":type(exc).__name__})
        report = {"scope":"Real optical, SAR, U-Net, VQA, caption and uploaded change-QA requests; 6 sequential runs, then 6 rounds of 2 simultaneous users. Uploaded pair uses real dated CDSE display pixels; all image/answer heads derive locally from their input rasters.",
                  "target":{"max_concurrent_users":2, "api_or_image_p95_seconds":60, "failures":0, "backend_peak_rss_mib":1024, "processing_calls_per_requested_raster":1},
                  "runs":rows, "request_count":sum(r.get("api_calls",0) for r in rows),
                  "driver_peak_rss_mib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2}
        good = [r for r in rows if r["status"]=="passed"]
        report["p95_seconds"] = {key:float(np.quantile([r[key] for r in good], .95)) for key in ("numerical_seconds", "image_seconds", "total_seconds")} if good else {}
        report["backend_peak_rss_mib"] = max((r["backend_peak_rss_mib"] for r in good), default=0)
        report["passed"] = len(good)==18 and max(report["p95_seconds"][key] for key in ("numerical_seconds", "image_seconds"))<=60 and report["backend_peak_rss_mib"]<=1024 and all(r["numerical_processing_calls"]-r["numerical_auth_retries"]==(0 if r["mode"]=="change_vqa" else 1) and r["image_processing_calls"]-r["image_auth_retries"]==(1 if r["mode"] in ("optical","sar") else 0) for r in good)
        report["limitations"] = ["Backend RSS is process peak memory, including earlier requests; this bounded local workload does not establish long-term production capacity.", "Processing counts include authorization retries, separately identified. Duplicate check excludes rejected 401 submissions; catalogue/token calls are excluded."]
        output.write_text(json.dumps(report, indent=2))
        print(json.dumps({key:value for key,value in report.items() if key not in ("runs", "scope")}))
        assert report["passed"]


if __name__ == "__main__":
    asyncio.run(main())
