from datetime import datetime, timezone
from fastapi.testclient import TestClient
from app.main import app, service
from app.models import Scene

class FakeCDSE:
    async def search(self,params): return [Scene(id="S2_TEST",datetime=datetime(2025,2,2,tzinfo=timezone.utc),cloud_cover=3.4,bbox=params.bbox)]
    async def image(self,request,scene): return b"\x89PNG\r\n\x1a\n"

app.dependency_overrides[service]=lambda:FakeCDSE()
client=TestClient(app)
base="west=72.5&south=22.9&east=72.7&north=23.1&date_from=2025-01-01&date_to=2025-03-01"

def test_health(): assert client.get("/health").status_code==200
def test_search():
    response=client.get(f"/api/satellite/search?{base}"); assert response.status_code==200; assert response.json()[0]["id"]=="S2_TEST"
def test_image():
    response=client.post("/api/satellite/image",json={"west":72.5,"south":22.9,"east":72.7,"north":23.1,"date_from":"2025-01-01","date_to":"2025-03-01","width":512,"height":512}); assert response.status_code==200; assert response.headers["content-type"]=="image/png"
def test_invalid_bbox(): assert client.get(f"/api/satellite/search?{base.replace('west=72.5','west=-181')}").status_code==422
def test_reversed_bbox(): assert client.get(f"/api/satellite/search?{base.replace('west=72.5','west=73')}").status_code==422
