from datetime import datetime, timezone
from fastapi.testclient import TestClient
from app.main import app, infrastructure_service, service
from app.models import InfrastructureFeaturesResponse, InfrastructureHistoryResponse, InfrastructureYear, ProcessingProvenance, Scene
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
import numpy as np
import pytest

def provenance(scene):
    return ProcessingProvenance(collection=scene.collection, time_from=scene.datetime, time_to=scene.datetime,
        mosaicking_order="fixture", sources=[], raster_sha256="a"*64)

class FakeCDSE:
    def cached_scene(self,scene_id,*args): return None
    async def search(self,params): return [Scene(id="S2_TEST",datetime=datetime(2025,2,2,tzinfo=timezone.utc),cloud_cover=3.4,bbox=params.bbox)]
    async def search_sar(self,params): return [Scene(id="S1_TEST",datetime=datetime(2025,2,3,tzinfo=timezone.utc),cloud_cover=0,bbox=params.bbox,collection="sentinel-1-grd")]
    async def image(self,request,scene): return b"\x89PNG\r\n\x1a\n",provenance(scene)
    async def index_data(self,request,scene,index):
        values=np.array([[0.4,0.2],[0.5,-0.1]],dtype="float32")
        return values,np.ones((2,2),dtype=bool),provenance(scene)
    async def band_data(self,request,scene):
        bands={"B02":[[0.04,0.10],[0.05,0.10]],"B03":[[0.07,0.11],[0.08,0.11]],"B04":[[0.04,0.13],[0.05,0.13]],
               "B08":[[0.40,0.17],[0.35,0.17]],"B11":[[0.20,0.21],[0.22,0.21]]}
        return {k:np.array(v,dtype="float32") for k,v in bands.items()},np.ones((2,2),dtype=bool),provenance(scene)
    async def sar_data(self,request,scene):
        vv=np.array([[-20,-7],[-12,-5]],dtype="float32"); vh=vv-6
        return vv,vh,np.ones((2,2),dtype=bool),provenance(scene)
    async def sar_image(self,request,scene): return b"\x89PNG\r\n\x1a\n",provenance(scene)

class FakeInfrastructure:
    async def history(self,request):
        return InfrastructureHistoryResponse(records=[InfrastructureYear(year=2017,building_count=10,building_area_km2=0.1,road_length_km=5,shop_count=2,amenity_count=3),InfrastructureYear(year=2026,building_count=20,building_area_km2=0.2,road_length_km=7,shop_count=4,amenity_count=6)],limitations=[])
    async def features(self,request):
        return InfrastructureFeaturesResponse(features=[{"type":"Feature","geometry":{"type":"Polygon","coordinates":[[[72.5,22.9],[72.51,22.9],[72.51,22.91],[72.5,22.9]]]},"properties":{"category":"building","building":"yes","osm_id":"way/1"}}],feature_count=1,truncated=False)

app.dependency_overrides[service]=lambda:FakeCDSE()
app.dependency_overrides[infrastructure_service]=lambda:FakeInfrastructure()
client=TestClient(app)
base={"west":72.5,"south":22.9,"east":72.7,"north":23.1,"date_from":"2025-01-01","date_to":"2025-03-01"}

def test_health(): assert client.get("/health").status_code==200
def test_search():
    response=client.post("/api/satellite/search",json=base); assert response.status_code==200; assert response.json()[0]["id"]=="S2_TEST"
def test_image():
    response=client.post("/api/satellite/image",json={"west":72.5,"south":22.9,"east":72.7,"north":23.1,"date_from":"2025-01-01","date_to":"2025-03-01","width":512,"height":512}); assert response.status_code==200; assert response.headers["content-type"]=="image/png"
def test_evidence_image():
    response=client.post("/api/satellite/image",json={"west":72.5,"south":22.9,"east":72.7,"north":23.1,"date_from":"2025-01-01","date_to":"2025-03-01","width":512,"height":512,"render":"ndbi"}); assert response.status_code==200
def test_rejects_unknown_render_mode():
    response=client.post("/api/satellite/image",json={"west":72.5,"south":22.9,"east":72.7,"north":23.1,"date_from":"2025-01-01","date_to":"2025-03-01","width":512,"height":512,"render":"fake"}); assert response.status_code==422
def test_invalid_bbox(): assert client.post("/api/satellite/search",json={**base,"west":-181}).status_code==422
def test_reversed_bbox(): assert client.post("/api/satellite/search",json={**base,"west":73}).status_code==422

def test_rejects_oversized_aoi():
    assert client.post("/api/satellite/search",json={**base,"east":75}).status_code==422

def test_security_headers():
    response=client.get("/health")
    assert response.headers["x-content-type-options"]=="nosniff"
    assert response.headers["cache-control"]=="no-store"
    assert response.headers["content-security-policy"].startswith("default-src 'none'")
    assert response.headers["cross-origin-resource-policy"]=="same-site"

def test_geotiff_validation():
    profile={"driver":"GTiff","width":2,"height":2,"count":1,"dtype":"uint8","crs":"EPSG:4326","transform":from_bounds(72.5,22.9,72.7,23.1,2,2)}
    with MemoryFile() as memory:
        with memory.open(**profile) as dataset: dataset.write(np.ones((1,2,2),dtype="uint8"))
        response=client.post("/api/uploads/geotiff/validate",files={"file":("aoi.tif",memory.read(),"image/tiff")})
    assert response.status_code==200
    assert response.json()["has_georeferencing"] is True

def test_rejects_fake_tiff():
    response=client.post("/api/uploads/geotiff/validate",files={"file":("fake.tif",b"not a tiff","image/tiff")})
    assert response.status_code==415

def test_verified_question_analysis():
    response=client.post("/api/analysis/question",json={**base,"width":512,"height":512,"question":"Where is vegetation concentrated?"})
    assert response.status_code==200
    payload=response.json()
    assert payload["intent"]=="vegetation"
    assert payload["statistics"]["index"]=="ndvi"
    assert payload["confidence_kind"]=="data_quality"

def test_rejects_unsupported_question():
    response=client.post("/api/analysis/question",json={**base,"width":512,"height":512,"question":"What is the weather tomorrow?"})
    assert response.status_code==422

def test_change_analysis():
    request={"west":72.5,"south":22.9,"east":72.7,"north":23.1,"before_from":"2017-01-01","before_to":"2017-12-31","after_from":"2025-01-01","after_to":"2025-12-31","index":"ndbi","width":256,"height":256}
    response=client.post("/api/analysis/change",json=request)
    assert response.status_code==200
    payload=response.json()
    assert payload["index"]=="ndbi"
    assert payload["confidence_kind"]=="data_quality"
    assert payload["valid_fraction"]==1.0

def test_change_area_excludes_pixels_missing_from_either_scene(monkeypatch):
    partial = False
    async def index_data(self, request, scene, index):
        before = request.date_from.year == 2017
        values = np.zeros((2, 2), dtype="float32") if before else np.array([[0.5, -0.5], [0.5, -0.5]], dtype="float32")
        mask = np.ones((2, 2), dtype=bool)
        if partial:
            mask[1, 1 if before else 0] = False
        return values, mask, provenance(scene)
    monkeypatch.setattr(FakeCDSE, "index_data", index_data)
    request = {"west":72.5,"south":22.9,"east":72.7,"north":23.1,"before_from":"2017-01-01","before_to":"2017-12-31","after_from":"2025-01-01","after_to":"2025-12-31","index":"ndvi","width":256,"height":256}
    full_response = client.post("/api/analysis/change", json=request)
    assert full_response.status_code == 200
    full = full_response.json()
    assert full["estimated_gain_km2"] > 0 and full["estimated_loss_km2"] > 0
    partial = True
    partial_response = client.post("/api/analysis/change", json=request)
    assert partial_response.status_code == 200
    measured = partial_response.json()
    assert measured["valid_fraction"] == 0.5
    assert measured["gain_fraction"] == full["gain_fraction"] == 0.5
    assert measured["loss_fraction"] == full["loss_fraction"] == 0.5
    from app.main import bbox_area_km2
    # Only the northern row intersects both masks; use its latitude-dependent area.
    northern_half=bbox_area_km2([72.5,23.0,72.7,23.1])
    assert measured["estimated_gain_km2"] == pytest.approx(northern_half/2,abs=0.001)
    assert measured["estimated_loss_km2"] == pytest.approx(northern_half/2,abs=0.001)

def test_change_periods_must_not_overlap():
    request={"west":72.5,"south":22.9,"east":72.7,"north":23.1,"before_from":"2025-01-01","before_to":"2025-06-01","after_from":"2025-05-01","after_to":"2025-12-31"}
    assert client.post("/api/analysis/change",json=request).status_code==422

def test_infrastructure_history():
    response=client.post("/api/infrastructure/history",json={"west":72.5,"south":22.9,"east":72.7,"north":23.1,"year_from":2017,"year_to":2026})
    assert response.status_code==200
    assert response.json()["records"][-1]["building_count"]==20

def test_infrastructure_history_limits_large_areas():
    response=client.post("/api/infrastructure/history",json={"west":72.0,"south":22.0,"east":73.0,"north":23.0,"year_from":2017,"year_to":2026})
    assert response.status_code==422

def test_detailed_infrastructure_features():
    response=client.post("/api/infrastructure/features",json={"west":72.50,"south":22.90,"east":72.53,"north":22.93})
    assert response.status_code==200
    payload=response.json()
    assert payload["type"]=="FeatureCollection"
    assert payload["feature_count"]==1
    assert payload["features"][0]["properties"]["category"]=="building"

def test_detailed_infrastructure_limits_large_areas():
    response=client.post("/api/infrastructure/features",json={"west":72.50,"south":22.90,"east":72.55,"north":22.95})
    assert response.status_code==422

def test_sar_analysis():
    response=client.post("/api/analysis/sar",json={**base,"width":256,"height":256,"question":"Find possible flood water with radar"})
    assert response.status_code==200
    payload=response.json()
    assert payload["intent"]=="surface_water"
    assert payload["scene"]["collection"]=="sentinel-1-grd"
    assert payload["statistics"]["valid_fraction"]==1.0

def test_sar_image():
    response=client.post("/api/satellite/sar-image",json={**base,"width":256,"height":256})
    assert response.status_code==200
    assert response.headers["content-type"]=="image/png"


def test_planned_canopy_analysis_uses_ndvi_without_keyword_guessing():
    response=client.post("/api/analysis/question",json={**base,"width":256,"height":256,"question":"Measure tree canopy","analysis_index":"ndvi"})
    assert response.status_code==200
    assert response.json()["statistics"]["index"]=="ndvi"

def test_rejects_unverified_analysis_tool():
    response=client.post("/api/analysis/question",json={**base,"question":"Measure anything","analysis_index":"arbitrary_tool"})
    assert response.status_code==422
