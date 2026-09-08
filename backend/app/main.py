from typing import Annotated
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from .cdse import CDSEClient
from .config import Settings, get_settings
from .models import ImageRequest, Scene, SearchParams

app=FastAPI(title="SatQuery API",version="0.1.0",description="On-demand Sentinel-2 L2A scene search and rendering")
settings=get_settings(); app.add_middleware(CORSMiddleware,allow_origins=settings.origins,allow_methods=["GET","POST"],allow_headers=["*"],allow_credentials=True)

def service(config:Settings=Depends(get_settings))->CDSEClient:
    if not hasattr(app.state,"cdse"): app.state.cdse=CDSEClient(config)
    return app.state.cdse

@app.get("/health")
async def health(): return {"status":"ok","collection":"sentinel-2-l2a","credentials_configured":bool(settings.cdse_client_id and settings.cdse_client_secret)}

@app.get("/api/satellite/search",response_model=list[Scene])
async def search(params:Annotated[SearchParams,Query()],client:CDSEClient=Depends(service)): return await client.search(params)

@app.post("/api/satellite/image",responses={200:{"content":{"image/png":{}}}})
async def image(request:ImageRequest,client:CDSEClient=Depends(service)):
    scenes=await client.search(request); scene=next((s for s in scenes if s.id==request.scene_id),None) if request.scene_id else (scenes[0] if scenes else None)
    if scene is None: raise HTTPException(404,"No matching low-cloud Sentinel-2 L2A scene was found")
    data=await client.image(request,scene)
    return Response(data,media_type="image/png",headers={"X-SatQuery-Scene-Id":scene.id,"X-SatQuery-Cloud-Cover":str(scene.cloud_cover),"Cache-Control":"private, max-age=3600"})
