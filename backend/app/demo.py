"""Demo mode: replay one recorded real run so the app can be tried without keys.

Turn on with SATQUERY_DEMO=1. Every replayed response carries the header
X-SatQuery-Demo: 1, /health reports demo=true, and the frontend shows a banner.
Results are always the recorded Ahmedabad sample, whatever area is selected.
Recordings are made by scripts/record_demo.py from real Sentinel data.
"""

import json
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import JSONResponse, Response

from .assistant import requested_index, supported_request
from .optical_questions import LEGACY_INDEX, optical_question_id
from .sar_questions import LABELS as SAR_LABELS
from .sar_questions import sar_answer, sar_target
from .models import SarAnalysisRequest

DEMO_DIR = Path(__file__).resolve().parents[1] / "demo"
DEMO_HEADER = {"X-SatQuery-Demo": "1"}
NOT_RECORDED = (
    "This question is not in the recorded demo sample. Demo mode replays vegetation, surface water and "
    "built-up (optical) and water/flood or rough surfaces (radar); run the live app with keys for the others."
)
NOT_IN_DEMO = (
    "Demo mode replays a cached Ahmedabad sample. This feature needs a live backend with keys (see README)."
)
INDEXES = ("ndvi", "ndwi", "ndbi")
REPLAYED = frozenset(
    {
        "/api/analysis/plan",
        "/api/satellite/search",
        "/api/analysis/question",
        "/api/analysis/change",
        "/api/analysis/sar",
        "/api/satellite/sar-image",
        "/api/analysis/landcover",
        "/api/satellite/image",
    }
)

# Other live-data endpoints answer "not in demo" instead of calling Copernicus
# for numbers that would not match the sample. GeoTIFF uploads and the map's
# OpenStreetMap overlay (/api/infrastructure/features) still work as usual.
LIVE_ONLY_PREFIXES = ("/api/analysis/", "/api/satellite/", "/api/infrastructure/history")


@lru_cache
def manifest() -> dict:
    """Load the cached demo replay manifest."""
    return json.loads((DEMO_DIR / "manifest.json").read_text())


def demo_plan(question: str, context_index: str | None = None) -> dict:
    """Rule-based planning (the same grounding the LLM output is checked against)."""
    text = question.strip()
    if context_index and requested_index(text) is None:
        text = f"{context_index}: {text}"
    mode, years = supported_request(text)
    index = requested_index(text) if mode in ("current", "change") else None
    meta = manifest()["_meta"]
    if mode == "change":
        # Only one comparison was recorded; say so through the returned years.
        years = [meta["before_year"], meta["after_year"]]
    return {
        "mode": mode,
        "index": index or ("ndbi" if mode == "sar" else "ndvi"),
        "before_year": years[0] if mode == "change" else None,
        "after_year": years[1] if mode == "change" else None,
        "model": "demo rules (no LLM, cached sample)",
        "privacy": {"processed_locally": True, "redacted_categories": []},
    }


def _entry(name: str) -> Response:
    item = manifest()[name]
    headers = {**item.get("headers", {}), **DEMO_HEADER}
    if item.get("file"):
        return Response((DEMO_DIR / item["file"]).read_bytes(), media_type="image/png", headers=headers)
    return JSONResponse(item["json"], headers=headers)


def _index(body: dict, key: str) -> str:
    value = body.get(key)
    return value if value in INDEXES else "ndvi"


def replay(path: str, body: dict) -> Response:
    """Return a recorded demo response for a request, if one exists."""
    try:
        if path == "/api/analysis/plan":
            question = body.get("question")
            if not isinstance(question, str) or len(question.strip()) < 3:
                raise HTTPException(422, "Ask a question of at least 3 characters.")
            return JSONResponse(demo_plan(question, body.get("context_index")), headers=DEMO_HEADER)
        if path == "/api/satellite/search":
            return _entry("search")
        if path == "/api/analysis/question":
            question = body.get("question")
            index = body.get("analysis_index")
            picked = body.get("question_id")
            question_id = optical_question_id(
                question if isinstance(question, str) else "",
                picked if isinstance(picked, str) else None,
                index if index in INDEXES else None,
            )
            recorded = {name: key for key, name in LEGACY_INDEX.items()}
            if question_id not in recorded:
                raise HTTPException(422, NOT_RECORDED)
            item = manifest()[f"question-{recorded[question_id]}"]
            payload = {**item["json"], "question_id": question_id}
            return JSONResponse(payload, headers={**item.get("headers", {}), **DEMO_HEADER})
        if path == "/api/analysis/change":
            return _entry(f"change-{_index(body, 'index')}")
        if path == "/api/analysis/sar":
            # No question sent: use the API's default radar question (surface water / flood signal).
            question = body.get("question", SarAnalysisRequest.model_fields["question"].default)
            index = body.get("analysis_index")
            picked = body.get("question_id")
            target = sar_target(
                question if isinstance(question, str) else "",
                index if isinstance(index, str) else None,
                picked if isinstance(picked, str) else None,
            )
            if target not in ("surface_water", "rough_surface"):
                raise HTTPException(422, NOT_RECORDED)
            item = manifest()["sar"]
            recorded = dict(item["json"])
            stats = recorded["statistics"]
            recorded["intent"], recorded["answer"] = sar_answer(
                target, stats["low_backscatter_fraction"], stats["strong_backscatter_fraction"]
            )
            recorded["question_id"] = target
            stats = recorded["statistics"] = dict(stats)
            stats["target_label"] = SAR_LABELS[target]
            stats["target_fraction"] = stats[
                "low_backscatter_fraction" if target == "surface_water" else "strong_backscatter_fraction"
            ]
            return JSONResponse(recorded, headers={**item.get("headers", {}), **DEMO_HEADER})
        if path == "/api/satellite/sar-image":
            return _entry("sar-image")
        if path == "/api/analysis/landcover":
            return _entry("landcover")
        if path == "/api/satellite/image":
            data = manifest()
            period = "current"
            for candidate in ("before", "after"):
                if any(
                    data[f"change-{i}"]["json"][f"{candidate}_scene"]["id"] == body.get("scene_id")
                    for i in INDEXES
                ):
                    period = candidate
            render = body.get("render")
            return _entry(f"image-{period}-{render if render in INDEXES else 'rgb'}")
    except HTTPException as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=DEMO_HEADER)
    return JSONResponse({"detail": NOT_IN_DEMO}, status_code=503, headers=DEMO_HEADER)
