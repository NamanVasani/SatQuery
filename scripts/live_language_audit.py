"""Local Ollama paraphrase/follow-up audit, without satellite processing."""
import asyncio
import json
from pathlib import Path
import httpx

CASES = [
    ("How green is Ahmedabad?", None, "current", "ndvi"),
    ("Has water coverage changed near this city between 2020 and 2024?", None, "change", "ndwi"),
    ("What does the radar show in this area?", None, "sar", None),
    ("Is this area becoming more built up?", None, "change", "ndbi"),
    ("Show vegetation changes here since 2019", None, "change", "ndvi"),
    ("Compare this area between 2020 and 2024", "ndvi", "change", "ndvi"),
    ("And what about water?", "ndvi", "current", "ndwi"),
    ("What about this area?", "ndwi", "current", "ndwi"),
]


async def main():
    rows = []
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8004", timeout=90, trust_env=False) as client:
        for question, context, mode, index in CASES:
            response = await client.post("/api/analysis/plan", json={"question":question, "context_index":context})
            result = response.json()
            passed = response.status_code == 200 and result["mode"] == mode and (index is None or result["index"] == index)
            rows.append({"question":question, "context_index":context, "status":response.status_code, "plan":result, "passed":passed})
        for question in ("How many people are there?", "Is this water safe to drink?", "Compare water and vegetation between 2020 and 2024"):
            response = await client.post("/api/analysis/plan", json={"question":question})
            rows.append({"question":question, "status":response.status_code, "passed":response.status_code == 422})
    output = Path("qa-output/live-language-audit.json")
    output.write_text(json.dumps({"scope":"Real local Ollama plans; place matching tested separately in UI and namedPlaces checks", "checks":rows}, indent=2))
    print(json.dumps({"passed":sum(row["passed"] for row in rows), "total":len(rows)}))
    assert all(row["passed"] for row in rows), [row for row in rows if not row["passed"]]


if __name__ == "__main__":
    asyncio.run(main())
