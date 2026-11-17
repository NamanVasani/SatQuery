"""Real-provider smoke and repeated/concurrent timing; never touches frozen labels."""
import asyncio
import hashlib
import json
from pathlib import Path
from time import perf_counter

import httpx


async def main():
    output = Path("qa-output/live-multispectral")
    output.mkdir(parents=True, exist_ok=True)
    body = dict(west=72.57, south=23.02, east=72.58, north=23.03,
                date_from="2025-01-01", date_to="2025-03-31", max_cloud_cover=30)
    rows = []
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8004", timeout=150, trust_env=False) as client:
        async def run(number):
            started = perf_counter()
            response = await client.post("/api/analysis/landcover", json=body)
            row = {"run": number, "seconds": round(perf_counter()-started, 3), "status": response.status_code}
            if response.is_success:
                result = response.json()
                row.update(model=result["model"], hash=result["model_sha256"], source=result["source_sha256"],
                           valid_fraction=result["valid_fraction"], fractions=sum(c["fraction"] for c in result["classes"]))
                assert result["source_sha256"] == result["provenance"]["raster_sha256"]
                assert result["model_sha256"] == "314b40ceb09085d89e1a0a8d36180963146e94598f487791a1aa605aff7cbf3e"
                (output / f"result-{number}.json").write_text(json.dumps(result))
                row["report_sha256"] = hashlib.sha256((output / f"result-{number}.json").read_bytes()).hexdigest()
            else:
                row["error"] = response.json().get("detail", "Request failed")
            rows.append(row)
            (output / "timings.json").write_text(json.dumps({"scope": "Real CDSE API; 2 sequential + 2 concurrent; smoke only, no sustained-load claim", "runs": rows}, indent=2))
            print(row, flush=True)
        await run(1)
        await run(2)
        await asyncio.gather(run(3), run(4))


if __name__ == "__main__":
    asyncio.run(main())
