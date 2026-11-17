"""Bounded public Overpass transport diagnostic; never reads application secrets."""
import argparse
import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
import httpx

async def main(output, providers):
    rows = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5), follow_redirects=True) as client:
        for host in providers:
            query = '[out:json][timeout:5];node["amenity"="hospital"](23.02,72.57,23.04,72.59);out body 20;'
            for method, path in (("GET", "/api/status"), ("POST", "/api/interpreter"), ("GET", "/api/interpreter")):
                started = time.monotonic()
                row = {"provider": host, "method": method, "path": path}
                try:
                    response = await client.request(method, host + path, **({"data": {"data": query}} if method == "POST" else {"params": {"data": query}} if "interpreter" in path else {}))
                    row.update(status=response.status_code, bytes=len(response.content))
                    if "interpreter" in path and response.is_success:
                        payload=response.json()
                        row.update(elements=len(payload.get("elements", [])), remark=payload.get("remark"), timestamp=payload.get("osm3s", {}).get("timestamp_osm_base"), data=payload.get("elements", [])[:3])
                    else:
                        row["response"] = response.text[:800]
                except (httpx.HTTPError, ValueError) as exc:
                    row["error"] = type(exc).__name__
                row["seconds"] = round(time.monotonic()-started, 3)
                rows.append(row)
                print(json.dumps(row), flush=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "checks": rows}, indent=2))

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--providers", nargs="+", default=["https://overpass-api.de", "https://overpass.private.coffee"])
    args=parser.parse_args()
    asyncio.run(main(args.output,args.providers))
