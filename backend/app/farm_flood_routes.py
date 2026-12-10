"""API routes for Farm health and Flood check (kept apart from main.py)."""

from fastapi import APIRouter, Depends, Request

from .cdse import CDSEClient
from .config import Settings, get_settings
from .farm_health import FarmHealthRequest, run_farm_health
from .flood_check import FloodCheckRequest, run_flood_check

router = APIRouter()


async def shared_client(request: Request, config: Settings = Depends(get_settings)) -> CDSEClient:
    """The same Copernicus client main.py uses (one token, one scene cache)."""
    state = request.app.state
    if not hasattr(state, "cdse"):
        state.cdse = CDSEClient(config)
    return state.cdse


@router.post("/api/analysis/farm-health")
async def farm_health(body: FarmHealthRequest, client: CDSEClient = Depends(shared_client)):
    """Crop greenness and leaf moisture of one field over the season, with weak-patch map and notes."""
    return await run_farm_health(client, body)


@router.post("/api/analysis/flood-check")
async def flood_check(body: FloodCheckRequest, client: CDSEClient = Depends(shared_client)):
    """Compare the latest Sentinel-1 radar picture with a dry-season one and measure new water."""
    return await run_flood_check(client, body)
