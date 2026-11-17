import asyncio
import json
import sqlite3
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException
from app import local_osm
from app.infrastructure import InfrastructureClient, mapped_features
from app.models import InfrastructureFeaturesRequest

REQ=InfrastructureFeaturesRequest(west=72.55,south=23.02,east=72.56,north=23.03)
RINGS=[{'hole':False,'points':[[70,20],[75,20],[75,25],[70,25],[70,20]]}]

def test_exact_viewport_limit_is_not_rejected_by_binary_roundoff():
    assert InfrastructureFeaturesRequest(west=72.57,south=23.02,east=72.61,north=23.06)
    with pytest.raises(ValueError):InfrastructureFeaturesRequest(west=72.57,south=23.02,east=72.610001,north=23.06)

def index(tmp_path,monkeypatch,elements=(),overrides=None):
    path=tmp_path/'streets.sqlite';monkeypatch.setattr(local_osm,'MAP_INDEX_PATH',path)
    metadata=dict(format_version=1,coverage=RINGS,source_updated_at='2026-11-03T21:24:23Z',source_sha256='a'*64,name='Test dated extract',source_url='https://download.geofabrik.de/test.osm.pbf')
    metadata.update(overrides or {})
    with sqlite3.connect(path) as db:
        db.executescript(f'pragma application_id={local_osm.APPLICATION_ID};create table metadata(key,value);create table elements(id integer primary key,payload text);create virtual table feature_bounds using rtree(id,min_lon,max_lon,min_lat,max_lat);')
        db.executemany('insert into metadata values(?,?)',[(k,json.dumps(v)) for k,v in metadata.items()])
        for i,element in enumerate(elements,1):
            points=element.get('geometry') or [element]
            xs=[p['lon'] for p in points];ys=[p['lat'] for p in points]
            db.execute('insert into elements values(?,?)',(i,json.dumps(element)))
            db.execute('insert into feature_bounds values(?,?,?,?,?)',(i,min(xs),max(xs),min(ys),max(ys)))
    return path

def test_coverage_holes_edges_and_poly_parser():
    rings=local_osm.parse_poly('region\n1\n70 20\n75 20\n75 25\n70 25\n70 20\nEND\n!2\n71 21\n72 21\n72 22\n71 22\n71 21\nEND\nEND\n')
    assert local_osm.covers_bbox(rings,REQ.bbox)
    assert not local_osm.covers_bbox(rings,[71.1,21.1,71.9,21.9])
    assert not local_osm.covers_bbox(rings,[70.5,20.5,72.5,22.5])
    assert not local_osm.covers_bbox(rings,[74.9,24.9,75.1,25.1])
    assert not local_osm.covers_bbox(rings,[-.13,51.5,-.12,51.51])

def test_real_index_query_preserves_data_source_and_skips_network(tmp_path,monkeypatch):
    hospital={'type':'node','id':123,'lon':72.555,'lat':23.025,'tags':{'name':'Mapped hospital','amenity':'hospital','beds':'42'}}
    index(tmp_path,monkeypatch,[hospital])
    with patch('app.infrastructure.httpx.AsyncClient',side_effect=AssertionError('Unexpected external request')):
        result=asyncio.run(InfrastructureClient().features(REQ))
    assert result.feature_count==1 and result.features[0]['properties']['beds']=='42'
    assert result.features[0]['properties']['category']=='hospital'
    assert result.source_kind=='local_extract' and result.source_sha256=='a'*64
    assert result.source_updated_at=='2026-11-03T21:24:23Z'
    assert result.source_name=='Test dated extract'

def test_inside_empty_is_distinct_from_uncovered(tmp_path,monkeypatch):
    index(tmp_path,monkeypatch)
    assert local_osm.local_elements(REQ)[0]['elements']==[]
    assert local_osm.local_elements(InfrastructureFeaturesRequest(west=-.13,south=51.5,east=-.12,north=51.51)) is None

@pytest.mark.parametrize('overrides',[{'source_sha256':''},{'source_updated_at':'bad'},{'format_version':2},{'source_updated_at':'2099-01-01T00:00:00Z'}])
def test_invalid_cache_has_actionable_error(tmp_path,monkeypatch,overrides):
    index(tmp_path,monkeypatch,overrides=overrides)
    with pytest.raises(HTTPException) as error:local_osm.local_elements(REQ)
    assert error.value.status_code==503 and 'Rebuild' in error.value.detail

def test_rtree_false_positive_is_excluded(tmp_path,monkeypatch):
    # Diagonal segment's bounding box intersects the viewport but its line does not.
    way={'type':'way','id':1,'tags':{'highway':'primary'},'geometry':[{'lon':72.54,'lat':23.029},{'lon':72.551,'lat':23.04}]}
    index(tmp_path,monkeypatch,[way])
    assert not local_osm.local_elements(REQ)[0]['elements']
    way['geometry']=[{'lon':72.54,'lat':23.025},{'lon':72.57,'lat':23.025}]
    assert local_osm._intersects(way,REQ.bbox)

def test_building_no_does_not_reclassify_road():
    result=mapped_features({'elements':[{'type':'way','id':1,'tags':{'building':'no','highway':'service'},'geometry':[{'lon':72.55,'lat':23.02},{'lon':72.56,'lat':23.03}]}]},'https://example.org')
    assert result.features[0]['properties']['category']=='road'

def test_overload_has_cooldown_and_no_blind_retry():
    calls=[];real=httpx.AsyncClient;client=InfrastructureClient()
    def reply(request):calls.append(request);return httpx.Response(429)
    async def check():
        for _ in range(2):
            with pytest.raises(HTTPException):await client.features(REQ)
            await asyncio.sleep(0)
    with patch('app.infrastructure.httpx.AsyncClient',side_effect=lambda **kw:real(transport=httpx.MockTransport(reply),**kw)):
        asyncio.run(check())
    assert len(calls)==2

def test_cancellation_keeps_other_waiter_and_stops_last_job():
    async def check():
        client=InfrastructureClient();started=asyncio.Event();stopped=asyncio.Event()
        async def slow(request):
            started.set()
            try:await asyncio.sleep(60)
            finally:stopped.set()
        client._features=slow
        first=asyncio.create_task(client.features(REQ));await started.wait()
        second=asyncio.create_task(client.features(REQ))
        while client._feature_waiters.get(tuple(REQ.bbox))!=2:await asyncio.sleep(0)
        first.cancel();await asyncio.gather(first,return_exceptions=True)
        assert not stopped.is_set()
        second.cancel();await asyncio.gather(second,return_exceptions=True)
        await asyncio.wait_for(stopped.wait(),1)
        await asyncio.sleep(0)
        assert not client._feature_jobs and not client._feature_waiters
    asyncio.run(check())

def test_endpoint_disconnect_cancels_provider_work():
    from app.main import infrastructure_features
    from starlette.requests import Request
    async def check():
        started=asyncio.Event();stopped=asyncio.Event()
        class Slow:
            async def features(self,request):
                started.set()
                try:await asyncio.sleep(60)
                finally:stopped.set()
        async def receive():
            await started.wait();return {'type':'http.disconnect'}
        request=Request({'type':'http','method':'POST','path':'/'},receive)
        response=await asyncio.wait_for(infrastructure_features(REQ,request,Slow()),1)
        assert response.status_code==499 and stopped.is_set()
    asyncio.run(check())

def test_provider_failure_returns_json_through_disconnect_watcher():
    from fastapi.testclient import TestClient
    from app.main import app,infrastructure_service,request_times
    class Failed:
        async def features(self,request):raise HTTPException(502,'Actual provider unavailable')
    previous=app.dependency_overrides.copy();app.dependency_overrides[infrastructure_service]=lambda:Failed();request_times.clear()
    try:
        response=TestClient(app).post('/api/infrastructure/features',json=dict(west=72.55,south=23.02,east=72.56,north=23.03),headers={'Origin':'http://localhost:3000'})
        assert response.status_code==502 and response.json()['detail']=='Actual provider unavailable'
        assert response.headers['x-content-type-options']=='nosniff'
        assert response.headers['access-control-allow-origin']=='http://localhost:3000'
    finally:app.dependency_overrides.clear();app.dependency_overrides.update(previous)
