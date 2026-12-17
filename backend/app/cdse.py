from __future__ import annotations

import asyncio
import hashlib
import io
import json
import math
import tarfile
from email.parser import BytesParser
from email.policy import default
import time
from datetime import datetime, time as day_time, timedelta, timezone
import httpx
import numpy as np
from fastapi import HTTPException
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from .config import Settings
from .models import ImageRequest, ProcessingProvenance, Scene, SearchParams
from . import key_store
from .imagery import enhance_true_color, sharpen_png
from .performance import count_processing_call, count_auth_retry

# Plain-English messages for satellite sign-in problems (shown to users as-is).
AUTH_NOT_CONFIGURED = (
    "Satellite data is not set up yet: the Copernicus key is missing. An admin needs to add it on the "
    "Admin page (or in the server settings)."
)
AUTH_REJECTED = (
    "Satellite service sign-in failed: Copernicus rejected SatQuery's key (it may have expired or been "
    "deleted). An admin needs to create a new Copernicus key and save it on the Admin page."
)
AUTH_UNAVAILABLE = (
    "The Copernicus satellite sign-in service is not answering right now. Please try again in a few minutes."
)
AUTH_BAD_REPLY = "The Copernicus satellite sign-in service sent an unexpected reply. Please try again later."

# True colour as 16-bit surface reflectance (x10000); imagery.enhance_true_color
# stretches each picture to its own contrast range (a fixed gain washed out deserts).
EVALSCRIPT = """//VERSION=3
function setup(){return {input:[\"B04\",\"B03\",\"B02\",\"SCL\",\"dataMask\"],output:{bands:4,sampleType:\"UINT16\"}}}
function evaluatePixel(s){return [Math.min(65535,Math.max(0,s.B04*10000)),Math.min(65535,Math.max(0,s.B03*10000)),Math.min(65535,Math.max(0,s.B02*10000)),s.dataMask]}
"""

INDEX_EVALSCRIPTS = {
    "ndvi": """//VERSION=3
function setup(){return {input:["B08","B04","SCL","dataMask"],output:{bands:2,sampleType:"FLOAT32"}}}
function evaluatePixel(s){let d=s.B08+s.B04;return [d===0?0:(s.B08-s.B04)/d,d===0?0:s.dataMask]}
""",
    "ndwi": """//VERSION=3
function setup(){return {input:["B03","B08","SCL","dataMask"],output:{bands:2,sampleType:"FLOAT32"}}}
function evaluatePixel(s){let d=s.B03+s.B08;return [d===0?0:(s.B03-s.B08)/d,d===0?0:s.dataMask]}
""",
    "ndbi": """//VERSION=3
function setup(){return {input:["B11","B08","SCL","dataMask"],output:{bands:2,sampleType:"FLOAT32"}}}
function evaluatePixel(s){let d=s.B11+s.B08;return [d===0?0:(s.B11-s.B08)/d,d===0?0:s.dataMask]}
""",
}

MULTISPECTRAL_EVALSCRIPT = """//VERSION=3
function setup(){return {input:["B02","B03","B04","B08","B11","B12","SCL","dataMask"],output:{bands:7,sampleType:"FLOAT32"}}}
function evaluatePixel(s){return [s.B02,s.B03,s.B04,s.B08,s.B11,s.B12,s.dataMask]}
"""

# Surface reflectance for the multi-band optical questions (see optical_questions.py).
OPTICAL_BANDS = ("B02", "B03", "B04", "B08", "B11")
OPTICAL_BANDS_EVALSCRIPT = """//VERSION=3
function setup(){return {input:["B02","B03","B04","B08","B11","SCL","dataMask"],output:{bands:6,sampleType:"FLOAT32"}}}
function evaluatePixel(s){return [s.B02,s.B03,s.B04,s.B08,s.B11,s.dataMask]}
"""

VISUAL_EVALSCRIPTS = {
    "ndvi": """//VERSION=3
function setup(){return {input:["B11","B08","B04","B03","B02","SCL","dataMask"],output:{bands:4,sampleType:"AUTO"}}}
function evaluatePixel(s){let d=s.B08+s.B04;if(d===0)return [0,0,0,0];let i=(s.B08-s.B04)/d,g=3.0,wet=(s.B03-s.B11)>0||(s.B03-s.B08)>0;if(i>0.30&&!wet){let t=Math.min(1,Math.max(0,(i-0.30)/0.55));return [Math.max(0,0.35*(1-t)),Math.min(1,0.75+0.25*t),Math.max(0,0.12*(1-t)),s.dataMask];}let r=Math.min(1,Math.pow(Math.max(0,s.B04*g),0.85)*0.8),gr=Math.min(1,Math.pow(Math.max(0,s.B03*g),0.85)*0.8),b=Math.min(1,Math.pow(Math.max(0,s.B02*g),0.85)*0.8);return [r,gr,b,s.dataMask]}
""",
    "ndwi": """//VERSION=3
function setup(){return {input:["B03","B08","B04","B02","SCL","dataMask"],output:{bands:4,sampleType:"AUTO"}}}
function evaluatePixel(s){let d=s.B03+s.B08;if(d===0)return [0,0,0,0];let i=(s.B03-s.B08)/d,g=3.0;if(i>0.20){let t=Math.min(1,Math.max(0,(i-0.20)/0.50));return [Math.max(0,0.05*(1-t)),Math.min(1,0.45+0.35*t),Math.min(1,0.85+0.15*t),s.dataMask];}let r=Math.min(1,Math.pow(Math.max(0,s.B04*g),0.85)*0.8),gr=Math.min(1,Math.pow(Math.max(0,s.B03*g),0.85)*0.8),b=Math.min(1,Math.pow(Math.max(0,s.B02*g),0.85)*0.8);return [r,gr,b,s.dataMask]}
""",
    "ndbi": """//VERSION=3
function setup(){return {input:["B11","B08","B04","B03","B02","SCL","dataMask"],output:{bands:4,sampleType:"AUTO"}}}
function evaluatePixel(s){let d=s.B11+s.B08;if(d===0)return [0,0,0,0];let i=(s.B11-s.B08)/d,g=3.0;if(i>0.10){let t=Math.min(1,Math.max(0,(i-0.10)/0.50));return [Math.min(1,0.92+0.08*t),Math.max(0,0.52*(1-t*0.5)),Math.max(0,0.10*(1-t)),s.dataMask];}let r=Math.min(1,Math.pow(Math.max(0,s.B04*g),0.85)*0.8),gr=Math.min(1,Math.pow(Math.max(0,s.B03*g),0.85)*0.8),b=Math.min(1,Math.pow(Math.max(0,s.B02*g),0.85)*0.8);return [r,gr,b,s.dataMask]}
""",
    "ndmi": """//VERSION=3
function setup(){return {input:["B11","B08","B04","B03","B02","SCL","dataMask"],output:{bands:4,sampleType:"AUTO"}}}
function rt(a,b){return b===0?0:a/b}
function evaluatePixel(s){if(s.B08+s.B04===0)return [0,0,0,0];let nd=rt(s.B08-s.B04,s.B08+s.B04);let v=-rt(s.B08-s.B11,s.B08+s.B11),hit=nd>0.3&&v>0;if(hit){let t=Math.min(1,Math.max(0,(v-(0.0))/0.3));return [0.95+(-0.25)*t,0.76+(-0.41)*t,0.0+(0.00)*t,s.dataMask];}let g=3.0,r=Math.min(1,Math.pow(Math.max(0,s.B04*g),0.85)*0.8),gr=Math.min(1,Math.pow(Math.max(0,s.B03*g),0.85)*0.8),b=Math.min(1,Math.pow(Math.max(0,s.B02*g),0.85)*0.8);return [r,gr,b,s.dataMask]}
""",
    "mndwi": """//VERSION=3
function setup(){return {input:["B11","B08","B04","B03","B02","SCL","dataMask"],output:{bands:4,sampleType:"AUTO"}}}
function rt(a,b){return b===0?0:a/b}
function evaluatePixel(s){if(s.B08+s.B04===0)return [0,0,0,0];let nd=rt(s.B08-s.B04,s.B08+s.B04);let v=rt(s.B03-s.B11,s.B03+s.B11),hit=v>0;if(hit){let t=Math.min(1,Math.max(0,(v-(0.0))/0.5));return [0.1+(-0.10)*t,0.55+(0.35)*t,1.0+(0.00)*t,s.dataMask];}let g=3.0,r=Math.min(1,Math.pow(Math.max(0,s.B04*g),0.85)*0.8),gr=Math.min(1,Math.pow(Math.max(0,s.B03*g),0.85)*0.8),b=Math.min(1,Math.pow(Math.max(0,s.B02*g),0.85)*0.8);return [r,gr,b,s.dataMask]}
""",
    "bsi": """//VERSION=3
function setup(){return {input:["B11","B08","B04","B03","B02","SCL","dataMask"],output:{bands:4,sampleType:"AUTO"}}}
function rt(a,b){return b===0?0:a/b}
function evaluatePixel(s){if(s.B08+s.B04===0)return [0,0,0,0];let nd=rt(s.B08-s.B04,s.B08+s.B04);let v=rt((s.B11+s.B04)-(s.B08+s.B02),(s.B11+s.B04)+(s.B08+s.B02)),hit=v>0.10&&nd<0.2;if(hit){let t=Math.min(1,Math.max(0,(v-(0.1))/0.3));return [0.85+(-0.22)*t,0.63+(-0.37)*t,0.4+(-0.29)*t,s.dataMask];}let g=3.0,r=Math.min(1,Math.pow(Math.max(0,s.B04*g),0.85)*0.8),gr=Math.min(1,Math.pow(Math.max(0,s.B03*g),0.85)*0.8),b=Math.min(1,Math.pow(Math.max(0,s.B02*g),0.85)*0.8);return [r,gr,b,s.dataMask]}
""",
}

SAR_EVALSCRIPT = """//VERSION=3
function setup(){return {input:["VV","VH","dataMask"],output:{bands:3,sampleType:"FLOAT32"}}}
function evaluatePixel(s){if(!(s.VV>0&&s.VH>0))return [0,0,0];let vv=10*Math.log10(s.VV);let vh=10*Math.log10(s.VH);return [vv,vh,s.dataMask]}
"""
SAR_VISUAL_EVALSCRIPT = """//VERSION=3
function setup(){return {input:["VV","VH","dataMask"],output:{bands:4,sampleType:"AUTO"}}}
function norm(db,min,max){return Math.max(0,Math.min(1,(db-min)/(max-min)))}
function evaluatePixel(s){if(!(s.VV>0&&s.VH>0))return [0,0,0,0];let vv=10*Math.log10(s.VV);let vh=10*Math.log10(s.VH);let r=norm(vv,-22,2),g=norm(vh,-28,-3);return [r,g,Math.max(0,Math.min(1,r-g+.35)),s.dataMask]}
"""


def with_provenance(evalscript: str) -> str:
    # TILE exposes the source of each selected sample; SIMPLE hides its mosaic sources.
    """Add tile mosaicking to an evalscript so source scenes are reported."""
    return (
        evalscript.replace("output:{", 'mosaicking:"TILE",output:{').replace(
            "function evaluatePixel(s)", "function renderSample(s)"
        )
        + """
var usedSources = {};
function evaluatePixel(samples, scenes) {
  for (var i=0; i<samples.length; i++) {
    var sample = samples[i];
    var optical = setup().input.indexOf("SCL") !== -1;
    if (sample.dataMask && (!optical || [4,5,6,7].indexOf(sample.SCL) !== -1)) {
      var rendered = renderSample(sample);
      if (!rendered[rendered.length-1] || !rendered.every(Number.isFinite)) continue;
      var tile=scenes.tiles[i];
      usedSources[tile.shId]={id:tile.shId,datetime:tile.date,data_path:tile.dataPath,cloud_cover:tile.cloudCoverage === undefined ? null : tile.cloudCoverage};
      return rendered;
    }
  }
  return new Array(setup().output.bands).fill(0);
}
function updateOutputMetadata(scenes, inputMetadata, outputMetadata) {
  outputMetadata.userData={sources:Object.values(usedSources)};
}
"""
    )


def unpack_processing(response: httpx.Response, media_type: str, collection: str, start, end, order: str):
    """Split a Sentinel Hub processing response into raster bytes and provenance."""
    try:
        if len(response.content) > 65 * 1024 * 1024:
            raise ValueError("Oversized processing response")
        files = {}
        image_name = "default.png" if media_type == "image/png" else "default.tif"
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("multipart/"):
            message = BytesParser(policy=default).parsebytes(
                ("Content-Type: " + content_type + "\r\nMIME-Version: 1.0\r\n\r\n").encode()
                + response.content
            )
            if not message.is_multipart():
                raise ValueError("Invalid multipart response")
            part_names = {media_type: image_name, "application/json": "userdata.json"}
            parts = [
                (part_names.get(part.get_content_type()), part.get_payload(decode=True))
                for part in message.iter_parts()
            ]
        else:
            with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:*") as archive:
                if len(archive.getmembers()) != 2:
                    raise ValueError("Unexpected processing archive")
                parts = []
                for member in archive.getmembers():
                    if not member.isfile() or member.size > 32 * 1024 * 1024:
                        raise ValueError("Invalid processing part")
                    parts.append((member.name, archive.extractfile(member).read()))
        for name, data in parts:
            if (
                not isinstance(name, str)
                or name in files
                or not isinstance(data, bytes)
                or len(data) > 32 * 1024 * 1024
            ):
                raise ValueError("Invalid processing part")
            files[name] = data
        image_name = "default.png" if media_type == "image/png" else "default.tif"
        if set(files) != {image_name, "userdata.json"} or len(files["userdata.json"]) > 1024 * 1024:
            raise ValueError("Missing raster or source metadata")
        raster = files[image_name]
        if media_type == "image/png" and not raster.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid PNG")
        if media_type == "image/tiff" and not raster.startswith((b"II*\x00", b"MM\x00*")):
            raise ValueError("Invalid TIFF")
        metadata = json.loads(files["userdata.json"])
        provenance = ProcessingProvenance(
            collection=collection,
            time_from=start,
            time_to=end,
            mosaicking_order=order,
            sources=metadata["sources"],
            raster_sha256=hashlib.sha256(raster).hexdigest(),
        )
        if not provenance.sources:
            raise HTTPException(
                422,
                "No usable satellite pixels with contributing source metadata were returned. Try different dates or another area.",
            )
        if len(provenance.sources) > 200 or len({source.id for source in provenance.sources}) != len(
            provenance.sources
        ):
            raise ValueError("Invalid source list")
        if any(not start <= source.datetime < end for source in provenance.sources):
            raise ValueError("Source outside processing interval")
        return raster, provenance
    except (ValueError, TypeError, KeyError, AttributeError, tarfile.TarError) as exc:
        raise HTTPException(
            502, "Sentinel Hub returned an invalid raster or missing source metadata"
        ) from exc


RATE_LIMIT_DELAYS = (3.0, 6.0)
# Days either side of the chosen scene used to fill cloud and swath gaps. 30 made Sentinel Hub
# read so many tiles that large areas timed out; 15 still fills normal 5-day revisits.
OPTICAL_FILL_DAYS = 15
OPTICAL_TIMEOUT = 150
SAR_TIMEOUT = 180
PROCESSING_TIMEOUT = (
    "The satellite service took too long to build this picture. Try a smaller area, a shorter date range or "
    "the 512 size, then run again."
)


def fill_window(request, scene, days: int):
    """Window around the anchor scene, inside the requested dates.

    A single acquisition day often covers only part of an area (orbit swath
    edges render as empty wedges). Allowing nearby dates lets each pixel fall
    through to the next clear observation; the evalscript records every
    contributing source date in provenance.
    """
    day = scene.datetime.replace(hour=0, minute=0, second=0, microsecond=0)
    lower = datetime.combine(request.date_from, day_time.min, tzinfo=timezone.utc)
    upper = datetime.combine(request.date_to, day_time.min, tzinfo=timezone.utc) + timedelta(days=1)
    start = max(lower, day - timedelta(days=days))
    end = min(upper, day + timedelta(days=days + 1))
    # Always include the anchor scene's own day.
    return min(start, day), max(end, day + timedelta(days=1))


QUOTA_USED = (
    "The monthly satellite processing allowance of SatQuery's free Copernicus account is used up, so new "
    "satellite pictures cannot be made right now. It renews on {reset}. Saved reports, uploads and the map still "
    "work; an admin can also add a key from another Copernicus account on the Admin page."
)
RATE_LIMITED = (
    "The satellite service is busy with too many requests from SatQuery. Please wait a minute and try again."
)
PROCESSING_FAILED = (
    "The satellite service could not make this picture (error {code}). Please try again in a few minutes; if it "
    "keeps happening, try a smaller area or other dates."
)


def quota_reset_date(today: datetime | None = None) -> str:
    """First day of next month (UTC): Copernicus free processing allowances renew monthly."""
    now = today or datetime.now(timezone.utc)
    first = datetime(now.year + (now.month == 12), now.month % 12 + 1, 1, tzinfo=timezone.utc)
    return first.strftime("%d %B %Y").lstrip("0")


def processing_outcome(response: httpx.Response) -> None:
    """Record a processing call and turn provider errors into plain messages (never raw provider text)."""
    if not response.is_error:
        key_store.record_processing(True)
        return
    if response.status_code in (402, 403):
        # Sign-in still works but processing is refused: the account's processing units/requests are used up.
        key_store.record_processing(False, "quota")
        raise HTTPException(503, QUOTA_USED.format(reset=quota_reset_date()))
    if response.status_code == 429:
        key_store.record_processing(False, "rate")
        raise HTTPException(503, RATE_LIMITED)
    key_store.record_processing(False, "error")
    raise HTTPException(502, PROCESSING_FAILED.format(code=response.status_code))


class CDSEClient:
    """Client for Copernicus Data Space search and image processing."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()
        self._scene_cache: dict[str, Scene] = {}

    def cached_scene(
        self, scene_id: str | None, params: SearchParams, collection="sentinel-2-l2a"
    ) -> Scene | None:
        """Return a previously searched scene if it still matches the request."""
        scene = self._scene_cache.get(scene_id) if scene_id else None
        if (
            scene is None
            or scene.collection != collection
            or not params.date_from <= scene.datetime.date() <= params.date_to
        ):
            return None
        west, south, east, north = scene.bbox
        if east <= params.west or west >= params.east or north <= params.south or south >= params.north:
            return None
        if collection == "sentinel-2-l2a" and scene.cloud_cover > params.max_cloud_cover:
            return None
        return scene

    def _remember(self, scenes: list[Scene]) -> list[Scene]:
        for scene in scenes:
            self._scene_cache[scene.id] = scene
        while len(self._scene_cache) > 256:
            self._scene_cache.pop(next(iter(self._scene_cache)))
        return scenes

    async def token(self, client: httpx.AsyncClient) -> str:
        """Return a valid OAuth access token, refreshing it when it is about to expire."""
        if self._token and time.monotonic() < self._expires_at - 30:
            return self._token
        async with self._lock:
            if self._token and time.monotonic() < self._expires_at - 30:
                return self._token
            client_id, client_secret = self.credentials()
            if not client_id or not client_secret:
                key_store.record(False, "missing")
                raise HTTPException(503, AUTH_NOT_CONFIGURED)
            try:
                token, lifetime = await self.fetch_token(client, client_id, client_secret)
            except HTTPException as exc:
                key_store.record(False, "rejected" if exc.detail == AUTH_REJECTED else "unavailable")
                raise
            key_store.record(True)
            self._token = token
            self._expires_at = time.monotonic() + lifetime
            return self._token

    def credentials(self) -> tuple[str, str]:
        """The key saved from the Admin page if any, else the .env settings (secret as plain text, never logged)."""
        stored = key_store.stored_credentials()
        if stored:
            return stored
        secret = self.settings.cdse_client_secret
        return self.settings.cdse_client_id, secret.get_secret_value() if secret else ""

    def forget_token(self) -> None:
        """Drop the cached sign-in so the next request uses the newest key."""
        self._token = None
        self._expires_at = 0.0

    async def fetch_token(
        self, client: httpx.AsyncClient, client_id: str, client_secret: str
    ) -> tuple[str, float]:
        """Sign in to Copernicus with one key; returns (access token, lifetime seconds)."""
        for attempt in range(2):
            try:
                response = await client.post(
                    self.settings.token_url,
                    data={
                        "grant_type": "client_credentials",
                        "client_id": client_id,
                        "client_secret": client_secret,
                    },
                    timeout=10,
                )
                if response.status_code in (502, 503, 504) and attempt == 0:
                    await asyncio.sleep(0.25)
                    continue
                break
            except httpx.HTTPError as exc:
                if attempt == 0:
                    await asyncio.sleep(0.25)
                    continue
                raise HTTPException(502, AUTH_UNAVAILABLE) from exc
        if response.status_code in (502, 503, 504):
            raise HTTPException(502, AUTH_UNAVAILABLE)
        if response.is_error:
            raise HTTPException(502, AUTH_REJECTED)
        try:
            payload = response.json()
            token = payload["access_token"]
            lifetime = float(payload.get("expires_in", 600))
            if (
                not isinstance(token, str)
                or not token.strip()
                or not math.isfinite(lifetime)
                or lifetime <= 0
            ):
                raise ValueError("Invalid token or expiry")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise HTTPException(502, AUTH_BAD_REPLY) from exc
        return token, lifetime

    def _catalogue_scenes(self, response: httpx.Response, collection: str, rank_bbox=None) -> list[Scene]:
        try:
            features = response.json()["features"]
            if not isinstance(features, list):
                raise ValueError("Invalid feature list")
            if rank_bbox is not None:
                # Within each 10% cloud band: pictures covering the whole box first, then the newest.
                from .providers import rank_optical_items

                features = rank_optical_items(features, rank_bbox)
            scenes = []
            for item in features:
                props = item["properties"]
                if collection == "sentinel-1-grd":
                    polarizations = props["sar:polarizations"]
                    if not isinstance(polarizations, list) or any(
                        not isinstance(p, str) for p in polarizations
                    ):
                        raise ValueError("Invalid SAR polarization metadata")
                    if props["sar:instrument_mode"] != "IW" or not {"VV", "VH"}.issubset(polarizations):
                        continue
                scene = Scene(
                    id=item["id"],
                    datetime=props["datetime"],
                    cloud_cover=props.get("eo:cloud_cover", 100) if collection == "sentinel-2-l2a" else 0,
                    bbox=item["bbox"],
                    collection=item.get("collection", collection),
                    relative_orbit=props.get("sat:relative_orbit")
                    if collection == "sentinel-1-grd"
                    else None,
                )
                if scene.collection != collection:
                    raise ValueError("Unexpected collection")
                scenes.append(scene)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise HTTPException(502, "CDSE catalogue returned malformed scene data") from exc
        return self._remember(scenes)

    async def search(self, params: SearchParams) -> list[Scene]:
        """Search Sentinel-2 L2A scenes for the given area and dates."""
        body = {
            "collections": ["sentinel-2-l2a"],
            "bbox": params.bbox,
            "datetime": params.interval,
            "query": {"eo:cloud_cover": {"lte": params.max_cloud_cover}},
            "sortby": [
                {"field": "properties.eo:cloud_cover", "direction": "asc"},
                {"field": "properties.datetime", "direction": "desc"},
            ],
            # More than we show: the catalogue sorts by exact tile cloud %, so ten pictures at 0.01-0.04%
            # could all be weeks old while a clear picture from yesterday sat at 0.05% (Dubai: 19 Oct
            # picked on 13 Dec although 13 Dec was clear). We re-rank like the backup providers do.
            "limit": 50,
            "fields": {
                "include": [
                    "id",
                    "bbox",
                    "geometry",
                    "collection",
                    "properties.datetime",
                    "properties.eo:cloud_cover",
                ]
            },
        }
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(f"{self.settings.stac_url}/search", json=body)
        except httpx.HTTPError as exc:
            raise HTTPException(502, "CDSE catalogue search timed out") from exc
        if response.is_error:
            raise HTTPException(502, "CDSE catalogue search failed")
        return self._catalogue_scenes(response, "sentinel-2-l2a", rank_bbox=params.bbox)[:10]

    async def search_sar(self, params: SearchParams) -> list[Scene]:
        """Search Sentinel-1 GRD radar scenes for the given area and dates."""
        body = {
            "collections": ["sentinel-1-grd"],
            "bbox": params.bbox,
            "datetime": params.interval,
            "query": {"sar:instrument_mode": {"eq": "IW"}},
            "sortby": [{"field": "properties.datetime", "direction": "desc"}],
            "limit": 10,
            "fields": {
                "include": [
                    "id",
                    "bbox",
                    "collection",
                    "properties.datetime",
                    "properties.sar:instrument_mode",
                    "properties.sar:polarizations",
                    "properties.sat:relative_orbit",
                ]
            },
        }
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(f"{self.settings.stac_url}/search", json=body)
        except httpx.HTTPError as exc:
            raise HTTPException(502, "CDSE Sentinel-1 catalogue search timed out") from exc
        if response.is_error:
            raise HTTPException(502, "CDSE Sentinel-1 catalogue search failed")
        return self._catalogue_scenes(response, "sentinel-1-grd")

    async def image(self, request: ImageRequest, scene: Scene) -> tuple[bytes, ProcessingProvenance]:
        """Render a PNG image of a scene in the requested style."""
        evalscript = EVALSCRIPT if request.render == "true_color" else VISUAL_EVALSCRIPTS[request.render]
        true_color = request.render == "true_color"
        data, provenance = await self._process(
            request, scene, evalscript, "image/tiff" if true_color else "image/png", picture=True
        )
        try:
            data = enhance_true_color(data) if true_color else sharpen_png(data)
        except Exception as exc:
            raise HTTPException(502, "Sentinel Hub returned a picture that could not be read") from exc
        return data, provenance

    async def _authorized_process(self, client: httpx.AsyncClient, body: dict) -> httpx.Response:
        token = await self.token(client)
        count_processing_call()
        response = await client.post(
            self.settings.process_url,
            json=body,
            headers={"Authorization": f"Bearer {token}", "Accept": "multipart/mixed"},
        )
        if response.status_code == 401:
            count_auth_retry()
            # Revocation/clock drift can precede expires_in. Refresh once; never
            # retry quota errors or successful (potentially billable) processing.
            if self._token == token:
                self._token = None
            token = await self.token(client)
            count_processing_call()
            response = await client.post(
                self.settings.process_url,
                json=body,
                headers={"Authorization": f"Bearer {token}", "Accept": "multipart/mixed"},
            )
        # 429 is a short-lived per-minute rate limit: the request was rejected
        # unprocessed (not billed), so a bounded, delayed retry is safe.
        for delay in RATE_LIMIT_DELAYS:
            if response.status_code != 429:
                break
            try:
                wait = min(float(response.headers.get("retry-after", delay)), 10.0)
            except ValueError:
                wait = delay
            await asyncio.sleep(max(wait, 0))
            count_processing_call()
            response = await client.post(
                self.settings.process_url,
                json=body,
                headers={"Authorization": f"Bearer {token}", "Accept": "multipart/mixed"},
            )
        return response

    async def _process(
        self, request: ImageRequest, scene: Scene, evalscript: str, media_type: str, picture: bool = False
    ) -> tuple[bytes, ProcessingProvenance]:
        start, end = fill_window(request, scene, OPTICAL_FILL_DAYS)
        data_source = {
            "type": "sentinel-2-l2a",
            "dataFilter": {
                "timeRange": {
                    "from": start.isoformat().replace("+00:00", "Z"),
                    "to": end.isoformat().replace("+00:00", "Z"),
                },
                "maxCloudCoverage": request.max_cloud_cover,
                "mosaickingOrder": "leastCC",
            },
        }
        if picture:
            # Pictures only: smooth resampling instead of the blocky, aliased nearest-neighbour
            # default. Analysis rasters keep nearest so measured values are never blended.
            data_source["processing"] = {"upsampling": "BICUBIC", "downsampling": "BICUBIC"}
        body = {
            "input": {
                "bounds": {
                    "bbox": request.bbox,
                    "properties": {"crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"},
                },
                "data": [data_source],
            },
            "output": {
                "width": request.width,
                "height": request.height,
                "responses": [
                    {"identifier": "default", "format": {"type": media_type}},
                    {"identifier": "userdata", "format": {"type": "application/json"}},
                ],
            },
            "evalscript": with_provenance(evalscript),
        }
        try:
            async with httpx.AsyncClient(timeout=OPTICAL_TIMEOUT) as client:
                response = await self._authorized_process(client, body)
        except httpx.HTTPError as exc:
            raise HTTPException(504, PROCESSING_TIMEOUT) from exc
        processing_outcome(response)
        return unpack_processing(response, media_type, "sentinel-2-l2a", start, end, "leastCC")

    async def index_data(
        self, request: ImageRequest, scene: Scene, index: str
    ) -> tuple[np.ndarray, np.ndarray, ProcessingProvenance]:
        """Download raw spectral index values for a scene."""
        evalscript = INDEX_EVALSCRIPTS.get(index)
        if evalscript is None:
            raise HTTPException(422, "Unsupported spectral index")
        data, provenance = await self._process(request, scene, evalscript, "image/tiff")
        try:
            with MemoryFile(data) as memory, memory.open() as dataset:
                if dataset.shape != (request.height, request.width) or dataset.count != 2:
                    raise ValueError("Unexpected spectral grid or bands")
                self._validate_grid(dataset, request)
                values = dataset.read(1).astype("float32", copy=False)
                mask = dataset.read(2) == 1
        except Exception as exc:
            raise HTTPException(502, "Sentinel Hub returned an invalid analysis raster") from exc
        mask &= np.isfinite(values)
        return values, mask, provenance

    async def band_data(
        self, request: ImageRequest, scene: Scene
    ) -> tuple[dict[str, np.ndarray], np.ndarray, ProcessingProvenance]:
        """Download clear-pixel surface reflectance bands (B02, B03, B04, B08, B11) for a scene."""
        data, provenance = await self._process(request, scene, OPTICAL_BANDS_EVALSCRIPT, "image/tiff")
        try:
            with MemoryFile(data) as memory, memory.open() as dataset:
                if (
                    dataset.shape != (request.height, request.width)
                    or dataset.count != len(OPTICAL_BANDS) + 1
                ):
                    raise ValueError("Unexpected optical grid or bands")
                self._validate_grid(dataset, request)
                stack = dataset.read().astype("float32", copy=False)
        except Exception as exc:
            raise HTTPException(502, "Sentinel Hub returned an invalid analysis raster") from exc
        bands = {name: stack[i] for i, name in enumerate(OPTICAL_BANDS)}
        mask = (stack[-1] == 1) & np.all(np.isfinite(stack[:-1]), axis=0)
        return bands, mask, provenance

    async def multispectral_data(self, request: ImageRequest, scene: Scene):
        """Download the multispectral bands of a scene as an array."""
        data, provenance = await self._process(request, scene, MULTISPECTRAL_EVALSCRIPT, "image/tiff")
        try:
            with MemoryFile(data) as memory, memory.open() as raster:
                self._validate_grid(raster, request)
                if raster.count != 7 or raster.shape != (request.height, request.width):
                    raise ValueError("Unexpected multispectral dimensions")
        except Exception as exc:
            raise HTTPException(502, "Invalid multispectral analysis grid") from exc
        return data, provenance

    @staticmethod
    def _validate_grid(dataset, request):
        expected = from_bounds(*request.bbox, request.width, request.height)
        if (
            not dataset.crs
            or dataset.crs.to_epsg() != 4326
            or not np.allclose(tuple(dataset.transform), tuple(expected), rtol=1e-8, atol=1e-9)
        ):
            raise ValueError("Processing raster georeferencing differs from the requested WGS84 grid")

    async def sar_data(
        self, request: ImageRequest, scene: Scene
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, ProcessingProvenance]:
        """Download radar backscatter values for a Sentinel-1 scene."""
        data, provenance = await self._process_sar(request, scene, SAR_EVALSCRIPT, "image/tiff")
        try:
            with MemoryFile(data) as memory, memory.open() as dataset:
                if dataset.shape != (request.height, request.width) or dataset.count != 3:
                    raise ValueError("Unexpected SAR grid or bands")
                self._validate_grid(dataset, request)
                vv = dataset.read(1).astype("float32", copy=False)
                vh = dataset.read(2).astype("float32", copy=False)
                mask = dataset.read(3) == 1
        except Exception as exc:
            raise HTTPException(502, "Sentinel Hub returned an invalid SAR raster") from exc
        mask &= np.isfinite(vv) & np.isfinite(vh)
        return vv, vh, mask, provenance

    async def sar_image(self, request: ImageRequest, scene: Scene) -> tuple[bytes, ProcessingProvenance]:
        """Render a PNG preview of a Sentinel-1 radar scene."""
        return await self._process_sar(request, scene, SAR_VISUAL_EVALSCRIPT, "image/png")

    async def _process_sar(
        self, request: ImageRequest, scene: Scene, evalscript: str, media_type: str
    ) -> tuple[bytes, ProcessingProvenance]:
        start, end = fill_window(request, scene, 12)
        body = {
            "input": {
                "bounds": {
                    "bbox": request.bbox,
                    "properties": {"crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"},
                },
                "data": [
                    {
                        "type": "sentinel-1-grd",
                        "dataFilter": {
                            "timeRange": {
                                "from": start.isoformat().replace("+00:00", "Z"),
                                "to": end.isoformat().replace("+00:00", "Z"),
                            },
                            "polarization": "DV",
                            "acquisitionMode": "IW",
                            "mosaickingOrder": "mostRecent",
                        },
                        "processing": {
                            "orthorectify": "true",
                            "backCoeff": "GAMMA0_TERRAIN",
                            "demInstance": "COPERNICUS_30",
                            **(
                                {"upsampling": "BILINEAR", "downsampling": "BILINEAR"}
                                if media_type == "image/png"
                                else {}
                            ),
                        },
                    }
                ],
            },
            "output": {
                "width": request.width,
                "height": request.height,
                "responses": [
                    {"identifier": "default", "format": {"type": media_type}},
                    {"identifier": "userdata", "format": {"type": "application/json"}},
                ],
            },
            "evalscript": with_provenance(evalscript),
        }
        try:
            async with httpx.AsyncClient(timeout=SAR_TIMEOUT) as client:
                response = await self._authorized_process(client, body)
        except httpx.HTTPError as exc:
            raise HTTPException(504, PROCESSING_TIMEOUT) from exc
        processing_outcome(response)
        return unpack_processing(response, media_type, "sentinel-1-grd", start, end, "mostRecent")
