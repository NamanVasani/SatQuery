from __future__ import annotations

import asyncio
import time
import httpx
from fastapi import HTTPException
from .config import Settings
from .models import ImageRequest, Scene, SearchParams

EVALSCRIPT = """//VERSION=3
function setup(){return {input:[\"B04\",\"B03\",\"B02\",\"dataMask\"],output:{bands:4,sampleType:\"AUTO\"}}}
function evaluatePixel(s){let gain=2.5;return [gain*s.B04,gain*s.B03,gain*s.B02,s.dataMask]}
"""

class CDSEClient:
    def __init__(self, settings: Settings):
        self.settings=settings; self._token: str|None=None; self._expires_at=0.0; self._lock=asyncio.Lock()

    async def token(self, client:httpx.AsyncClient)->str:
        if self._token and time.monotonic()<self._expires_at-30:return self._token
        async with self._lock:
            if self._token and time.monotonic()<self._expires_at-30:return self._token
            if not self.settings.cdse_client_id or not self.settings.cdse_client_secret:
                raise HTTPException(503,"CDSE credentials are not configured")
            response=await client.post(self.settings.token_url,data={"grant_type":"client_credentials","client_id":self.settings.cdse_client_id,"client_secret":self.settings.cdse_client_secret})
            if response.is_error: raise HTTPException(502,"CDSE authentication failed")
            payload=response.json(); self._token=payload["access_token"]; self._expires_at=time.monotonic()+int(payload.get("expires_in",600)); return self._token

    async def search(self, params:SearchParams)->list[Scene]:
        body={"collections":["sentinel-2-l2a"],"bbox":params.bbox,"datetime":params.interval,"query":{"eo:cloud_cover":{"lte":params.max_cloud_cover}},"sortby":[{"field":"properties.eo:cloud_cover","direction":"asc"},{"field":"properties.datetime","direction":"desc"}],"limit":10,"fields":{"include":["id","bbox","collection","properties.datetime","properties.eo:cloud_cover"]}}
        async with httpx.AsyncClient(timeout=30) as client:
            response=await client.post(f"{self.settings.stac_url}/search",json=body)
        if response.is_error: raise HTTPException(502,"CDSE catalogue search failed")
        scenes=[]
        for item in response.json().get("features",[]):
            props=item.get("properties",{}); scenes.append(Scene(id=item["id"],datetime=props["datetime"],cloud_cover=props.get("eo:cloud_cover",100),bbox=item.get("bbox",params.bbox),collection=item.get("collection","sentinel-2-l2a")))
        return scenes

    async def image(self, request:ImageRequest, scene:Scene)->bytes:
        body={"input":{"bounds":{"bbox":request.bbox,"properties":{"crs":"http://www.opengis.net/def/crs/OGC/1.3/CRS84"}},"data":[{"type":"sentinel-2-l2a","dataFilter":{"timeRange":{"from":scene.datetime.isoformat().replace("+00:00","Z"),"to":scene.datetime.isoformat().replace("+00:00","Z")},"maxCloudCoverage":request.max_cloud_cover,"mosaickingOrder":"leastCC"}}]},"output":{"width":request.width,"height":request.height,"responses":[{"identifier":"default","format":{"type":"image/png"}}]},"evalscript":EVALSCRIPT}
        async with httpx.AsyncClient(timeout=90) as client:
            access_token=await self.token(client); response=await client.post(self.settings.process_url,json=body,headers={"Authorization":f"Bearer {access_token}"})
        if response.is_error: raise HTTPException(502,f"Sentinel Hub image processing failed ({response.status_code})")
        return response.content
