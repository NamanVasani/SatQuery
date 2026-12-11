from __future__ import annotations

import time
import asyncio
import logging
import math
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
import httpx
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from .names import label_from_tags
from .models import (
    InfrastructureFeaturesRequest,
    InfrastructureFeaturesResponse,
    InfrastructureHistoryRequest,
    InfrastructureHistoryResponse,
    InfrastructureYear,
)
from .config import Settings, get_settings

logger = logging.getLogger(__name__)

OHSOME_URL = "https://api.ohsome.org/v1"
OHSOME_V2_URL = "https://api.heigit.org/ohsome-api/v2-rc"
HISTORY_TIMEOUT_SECONDS = 12
OVERPASS_URLS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter")
OVERPASS_CH_HOST = "https://api.overpass.ch"
OVERPASS_CH_PUBLIC_URL = "https://overpass.ch/"
QUERIES = {
    "building_count": ("count", "building=* and building!=no and geometry:polygon", 1.0),
    "building_area_km2": ("area", "building=* and building!=no and geometry:polygon", 1_000_000.0),
    "road_length_km": ("length", "highway=* and geometry:line", 1_000.0),
    "shop_count": ("count", "shop=*", 1.0),
    "amenity_count": ("count", "amenity=*", 1.0),
}


def validate_feature_payload(payload):
    """Raise if an OpenStreetMap response is not in the expected shape."""
    if (
        not isinstance(payload.get("elements"), list)
        or payload.get("remark")
        or not isinstance(payload.get("osm3s", {}), dict)
    ):
        raise ValueError("Incomplete provider response")
    stamp = payload.get("osm3s", {}).get("timestamp_osm_base")
    if stamp is not None:
        date = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if date.tzinfo is None or date > datetime.now(timezone.utc):
            raise ValueError("Invalid OSM timestamp")
    for element in payload["elements"][:5000]:
        kind = element["type"]
        tags = element.get("tags", {})
        if kind not in {"node", "way", "relation"} or type(element["id"]) is not int or element["id"] <= 0:
            raise ValueError("Invalid mapped element")
        if not isinstance(tags, dict) or any(not isinstance(value, str) for value in tags.values()):
            raise ValueError("Invalid mapped tags")
        if kind == "node":
            points = [element]
        elif kind == "way":
            points = element.get("geometry", [])
        else:
            points = [element["center"]] if element.get("center") else []
        if not isinstance(points, list) or (kind == "way" and len(points) == 1):
            raise ValueError("Invalid mapped geometry")
        for point in points:
            lon, lat = point["lon"], point["lat"]
            if (
                type(lon) not in (int, float)
                or type(lat) not in (int, float)
                or not (-180 <= lon <= 180 and -90 <= lat <= 90)
            ):
                raise ValueError("Invalid mapped coordinates")


def mapped_features(payload, provider_url):
    """Convert OpenStreetMap elements into GeoJSON features."""
    validate_feature_payload(payload)
    features = []
    allowed = (
        "name",
        "name:en",
        "int_name",
        "building",
        "building:levels",
        "height",
        "shop",
        "amenity",
        "healthcare",
        "healthcare:speciality",
        "highway",
        "surface",
        "lanes",
        "maxspeed",
        "operator",
        "brand",
        "opening_hours",
        "wheelchair",
        "emergency",
        "beds",
        "phone",
        "contact:phone",
        "website",
        "contact:website",
        "addr:full",
        "addr:housenumber",
        "addr:street",
        "addr:suburb",
        "addr:city",
        "addr:postcode",
        "cuisine",
    )
    for element in payload["elements"][:5000]:
        tags = element.get("tags", {})
        geometry = None
        if element.get("type") == "node" and "lat" in element and "lon" in element:
            geometry = {"type": "Point", "coordinates": [element["lon"], element["lat"]]}
        elif element.get("type") == "way" and element.get("geometry"):
            coordinates = [[point["lon"], point["lat"]] for point in element["geometry"]]
            is_area = (
                (
                    tags.get("building") not in (None, "no")
                    or "shop" in tags
                    or "amenity" in tags
                    or "healthcare" in tags
                )
                and len(coordinates) > 3
                and coordinates[0] == coordinates[-1]
            )
            geometry = (
                {"type": "Polygon", "coordinates": [coordinates]}
                if is_area
                else {"type": "LineString", "coordinates": coordinates}
            )
        elif element.get("type") == "relation" and element.get("center"):
            # shortcut: relation complexes use their mapped centre; add ring assembly when precise complex footprints are needed.
            geometry = {"type": "Point", "coordinates": [element["center"]["lon"], element["center"]["lat"]]}
        if geometry is None:
            continue
        hospital = (
            tags.get("amenity") == "hospital"
            or tags.get("healthcare") == "hospital"
            or tags.get("building") == "hospital"
        )
        if hospital:
            category = "hospital"
        elif "healthcare" in tags or tags.get("amenity") in ("clinic", "doctors", "dentist", "pharmacy"):
            category = "healthcare"
        else:
            category = next(
                (
                    key
                    for key in ("shop", "amenity", "building")
                    if key in tags and (key != "building" or tags[key] != "no")
                ),
                "road",
            )
        properties = {key: tags[key] for key in allowed if key in tags}
        properties.update({"category": category, "osm_id": f'{element.get("type")}/{element.get("id")}'})
        label = label_from_tags(tags)
        if label:  # "English (local)", e.g. "Sheikh Zayed Road (شارع الشيخ زايد)"
            properties["display_name"] = label
        if element.get("type") == "relation":
            properties["mapped_as"] = "Complex centre point"
        features.append({"type": "Feature", "geometry": geometry, "properties": properties})
    result = InfrastructureFeaturesResponse(
        features=features,
        feature_count=len(features),
        truncated=len(payload["elements"]) > 5000 or bool(payload.get("truncated")),
        source_updated_at=payload.get("osm3s", {}).get("timestamp_osm_base"),
        provider_url=provider_url,
        retrieved_at=datetime.now(timezone.utc).isoformat(),
    )
    return result


# The keyless ohsome v1 API stopped serving anonymous requests on this date;
# after it, mapping history needs OHSOME_API_KEY (ohsome v2).
LEGACY_OHSOME_SUNSET = datetime(2026, 11, 30, tzinfo=timezone.utc)


class InfrastructureClient:
    """Fetches building history and map features from OpenStreetMap services."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._cache: dict[tuple[float, ...], tuple[float, InfrastructureHistoryResponse]] = {}
        self._feature_cache: dict[tuple[float, ...], tuple[float, InfrastructureFeaturesResponse]] = {}
        self._feature_jobs: dict[tuple[float, ...], asyncio.Task] = {}
        self._feature_waiters: dict[tuple[float, ...], int] = {}
        self._provider_after: dict[str, float] = {}
        self._local_jobs = asyncio.Semaphore(2)

    async def history(self, request: InfrastructureHistoryRequest) -> InfrastructureHistoryResponse:
        """Count mapped buildings per year for an area."""
        cache_key = tuple(request.bbox) + (request.year_from, request.year_to)
        cached = self._cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 3600:
            return cached[1]
        timestamps = ",".join(f"{year}-01-01" for year in range(request.year_from, request.year_to + 1))
        bbox = ",".join(str(value) for value in request.bbox)
        key = self.settings.ohsome_api_key
        use_v2 = bool(key and key.get_secret_value())
        provider_url = OHSOME_V2_URL if use_v2 else OHSOME_URL
        headers = {"User-Agent": "SatQuery-AI/0.1 (local research tool)"}
        if use_v2:
            headers["Authorization"] = key.get_secret_value()
        elif datetime.now(timezone.utc) >= LEGACY_OHSOME_SUNSET:
            raise HTTPException(
                503,
                # Operators: set OHSOME_API_KEY (free HeiGIT key) to switch this back on.
                "Building-count history from OpenStreetMap is not available on this server yet. "
                "The satellite change results are complete.",
            )
        async with httpx.AsyncClient(timeout=90, headers=headers, follow_redirects=False) as client:

            async def fetch(metric: str, measure: str, osm_filter: str, divisor: float):
                try:
                    if use_v2:
                        temporal = (
                            f"{request.year_from}-01-01"
                            if request.year_from == request.year_to
                            else {
                                "start": f"{request.year_from}-01-01",
                                "end": f"{request.year_to}-01-01",
                                "interval": "P1Y",
                            }
                        )
                        response = await client.post(
                            f"{provider_url}/stats/features/{measure}.json",
                            json={"aoi": request.bbox, "time": temporal, "filter": osm_filter, "clip": True},
                        )
                    else:
                        response = await client.post(
                            f"{provider_url}/elements/{measure}",
                            data={"bboxes": bbox, "time": timestamps, "filter": osm_filter},
                        )
                except httpx.HTTPError as exc:
                    raise HTTPException(
                        502, f"Infrastructure history provider timed out for {metric}"
                    ) from exc
                if response.status_code in (401, 403):
                    raise HTTPException(
                        502,
                        # Operators: the OHSOME_API_KEY (HeiGIT) was rejected.
                        "Building-count history from OpenStreetMap is not available right now. "
                        "The satellite change results are complete.",
                    )
                if response.status_code == 429:
                    raise HTTPException(
                        503,
                        "Mapping history provider quota is exhausted. Try later; satellite results remain usable.",
                    )
                if response.is_error:
                    raise HTTPException(502, f"Infrastructure history provider failed for {metric}")
                try:
                    rows = response.json()["result"]
                    if use_v2:
                        stamps, numbers = rows["timestamp"], rows["value"]
                        if (
                            not isinstance(stamps, list)
                            or not isinstance(numbers, list)
                            or len(stamps) != len(numbers)
                        ):
                            raise ValueError("Invalid columnar history records")
                        rows = [
                            {"timestamp": stamp, "value": number} for stamp, number in zip(stamps, numbers)
                        ]
                    if not isinstance(rows, list):
                        raise ValueError("Invalid history records")
                    values = {}
                    for item in rows:
                        stamp = datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00"))
                        year = stamp.year
                        value = float(item["value"])
                        if stamp != datetime(year, 1, 1, tzinfo=timezone.utc) or year in values:
                            raise ValueError("Unexpected or duplicate history timestamp")
                        if (
                            not math.isfinite(value)
                            or value < 0
                            or (measure == "count" and not value.is_integer())
                        ):
                            raise ValueError("Invalid history value")
                        values[year] = value / divisor
                    if set(values) != set(range(request.year_from, request.year_to + 1)):
                        raise ValueError("Incomplete history coverage")
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    raise HTTPException(
                        502,
                        f"Infrastructure history provider returned incomplete or invalid data for {metric}",
                    ) from exc
                return metric, values

            tasks = [
                asyncio.create_task(fetch(metric, measure, osm_filter, divisor))
                for metric, (measure, osm_filter, divisor) in QUERIES.items()
            ]
            try:
                async with asyncio.timeout(HISTORY_TIMEOUT_SECONDS):
                    results = await asyncio.gather(*tasks)
            except TimeoutError as exc:
                raise HTTPException(
                    504,
                    "Optional mapping history exceeded its 12-second budget. Satellite results remain usable.",
                ) from exc
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        by_metric = dict(results)
        records = []
        for year in range(request.year_from, request.year_to + 1):
            records.append(
                InfrastructureYear(
                    year=year,
                    building_count=round(by_metric["building_count"][year]),
                    building_area_km2=round(by_metric["building_area_km2"][year], 3),
                    road_length_km=round(by_metric["road_length_km"][year], 2),
                    shop_count=round(by_metric["shop_count"][year]),
                    amenity_count=round(by_metric["amenity_count"][year]),
                )
            )
        result = InfrastructureHistoryResponse(
            source=f"OpenStreetMap history via ohsome API {'v2' if use_v2 else 'v1'}",
            provider_url=provider_url,
            retrieved_at=datetime.now(timezone.utc).isoformat(),
            records=records,
            limitations=[
                "This is OpenStreetMap mapping history, not an authoritative construction or demolition register.",
                "A feature appearing in a later year may have existed earlier but not yet been mapped.",
                "Coverage and tagging completeness vary by location and year.",
            ],
        )
        if len(self._cache) >= 128:
            self._cache.pop(next(iter(self._cache)))
        self._cache[cache_key] = (time.monotonic(), result)
        return result

    async def features(self, request: InfrastructureFeaturesRequest) -> InfrastructureFeaturesResponse:
        """Return mapped roads and buildings for an area as GeoJSON."""
        from .local_osm import local_elements

        async with self._local_jobs:
            installed = await run_in_threadpool(local_elements, request)
        if installed is not None:
            payload, metadata = installed
            result = mapped_features(payload, metadata["source_url"])
            return result.model_copy(
                update={
                    "source_kind": "local_extract",
                    "source_name": metadata["name"],
                    "source_sha256": metadata["source_sha256"],
                }
            )
        cache_key = tuple(request.bbox)
        task = self._feature_jobs.get(cache_key)
        if task is None:
            task = asyncio.create_task(self._features(request))
            self._feature_jobs[cache_key] = task

            def finished(job):
                if self._feature_jobs.get(cache_key) is job:
                    self._feature_jobs.pop(cache_key, None)
                if not job.cancelled():
                    job.exception()

            task.add_done_callback(finished)
        self._feature_waiters[cache_key] = self._feature_waiters.get(cache_key, 0) + 1
        try:
            return await asyncio.shield(task)
        finally:
            remaining = self._feature_waiters.get(cache_key, 1) - 1
            if remaining:
                self._feature_waiters[cache_key] = remaining
            else:
                self._feature_waiters.pop(cache_key, None)
                if not task.done():
                    task.cancel()

    async def _features(self, request: InfrastructureFeaturesRequest) -> InfrastructureFeaturesResponse:
        cache_key = tuple(request.bbox)
        cached = self._feature_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 3600:
            return cached[1]
        west, south, east, north = request.bbox
        bbox = f"{south},{west},{north},{east}"
        query = f"""[out:json][timeout:8][maxsize:33554432];(
nwr["building"]["building"!="no"]({bbox});
nwr["shop"]({bbox});
nwr["amenity"]({bbox});
nwr["healthcare"]({bbox});
way["highway"]({bbox});
)->.all;
(node.all;way.all;);out body geom 5001;
rel.all;out tags center 5001;"""
        async with httpx.AsyncClient(
            timeout=30, headers={"User-Agent": "SatQuery-AI/0.1 (local research tool)"}
        ) as client:
            providers = []
            key = self.settings.overpass_api_key
            if key and key.get_secret_value().strip():
                providers.append(
                    (
                        f"{OVERPASS_CH_HOST}/v1/interpreter",
                        "overpass-ch-keyed",
                        OVERPASS_CH_PUBLIC_URL,
                        {"X-API-Key": key.get_secret_value().strip(), "Accept-Encoding": "identity"},
                    )
                )
            providers.extend((url, url, url, {"Accept-Encoding": "identity"}) for url in OVERPASS_URLS)
            for request_url, provider_id, public_url, provider_headers in providers:
                if self._provider_after.get(provider_id, 0) > time.monotonic():
                    continue
                response_encoding = "unknown"
                try:
                    async with (
                        asyncio.timeout(15),
                        client.stream(
                            "POST", request_url, data={"data": query}, headers=provider_headers
                        ) as streamed,
                    ):
                        response_encoding = streamed.headers.get("content-encoding", "identity")
                        streamed.raise_for_status()
                        chunks = []
                        size = 0
                        async for chunk in streamed.aiter_bytes():
                            size += len(chunk)
                            if size > 32 * 1024 * 1024:
                                raise ValueError("Oversized map response")
                            chunks.append(chunk)
                        response = httpx.Response(
                            streamed.status_code,
                            content=b"".join(chunks),
                            headers=streamed.headers,
                            request=streamed.request,
                        )
                    response.raise_for_status()
                    payload = response.json()
                    validate_feature_payload(payload)
                    break
                except (
                    httpx.HTTPError,
                    TimeoutError,
                    ValueError,
                    AttributeError,
                    KeyError,
                    TypeError,
                ) as exc:
                    # A refused/overloaded provider needs a pause, not another
                    # query on every map movement or manual retry.
                    if isinstance(exc, httpx.HTTPStatusError):
                        failure = f"http_{exc.response.status_code}"
                    elif isinstance(exc, (TimeoutError, httpx.TimeoutException)):
                        failure = "timeout"
                    elif isinstance(exc, ValueError):
                        failure = "invalid_or_oversized_response"
                    else:
                        failure = type(exc).__name__
                    logger.warning(
                        "Infrastructure detail provider %s failed (%s, encoding=%s)",
                        provider_id,
                        failure,
                        response_encoding,
                    )
                    pause = 30.0
                    if isinstance(exc, httpx.HTTPStatusError):
                        retry_after = exc.response.headers.get("Retry-After", "")
                        try:
                            requested = (
                                float(retry_after)
                                if retry_after.isdecimal()
                                else (
                                    parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)
                                ).total_seconds()
                            )
                            if math.isfinite(requested):
                                pause = max(pause, requested)
                        except (ValueError, TypeError, OverflowError):
                            pass
                    self._provider_after[provider_id] = time.monotonic() + pause
                    continue
            else:
                raise HTTPException(
                    502,
                    "Detailed infrastructure providers are unavailable or returned incomplete data. Try again shortly.",
                )
        result = mapped_features(payload, public_url)
        if len(self._feature_cache) >= 64:
            self._feature_cache.pop(next(iter(self._feature_cache)))
        self._feature_cache[cache_key] = (time.monotonic(), result)
        return result
