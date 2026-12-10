import asyncio
import hashlib
import io
import json
import subprocess
import tarfile
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import httpx
import numpy as np
import pytest
from fastapi import HTTPException

from app.cdse import CDSEClient, EVALSCRIPT, INDEX_EVALSCRIPTS, SAR_EVALSCRIPT, unpack_processing, with_provenance
from app.config import Settings
from app.models import ImageRequest, Scene

START=datetime(2025,2,2,tzinfo=timezone.utc)
END=START+timedelta(days=1)
SOURCE={'id':42,'datetime':'2025-02-02T10:00:00Z','data_path':'s3://sentinel-source/42'}
PNG=b'\x89PNG\r\n\x1a\n'


def response(files=None, multipart=False, unnamed=False):
    files=files or {'default.png':PNG,'userdata.json':json.dumps({'sources':[SOURCE]}).encode()}
    if multipart:
        body=b''.join(b'--boundary\r\nContent-Type: '+(b'application/json' if name.endswith('.json') else b'image/png')+b'\r\n'+(b'' if unnamed else b'Content-Disposition: attachment; filename="'+name.encode()+b'"\r\n')+b'\r\n'+data+b'\r\n' for name,data in files.items())+b'--boundary--\r\n'
        return httpx.Response(200,content=body,headers={'content-type':'multipart/mixed; boundary=boundary'})
    buffer=io.BytesIO()
    with tarfile.open(fileobj=buffer,mode='w') as archive:
        for name,data in files.items():
            member=tarfile.TarInfo(name);member.size=len(data);archive.addfile(member,io.BytesIO(data))
    return httpx.Response(200,content=buffer.getvalue(),headers={'content-type':'application/tar'})


@pytest.mark.parametrize('multipart',[False,True])
def test_source_metadata_belongs_to_returned_raster(multipart):
    data,provenance=unpack_processing(response(multipart=multipart),'image/png','sentinel-2-l2a',START,END,'leastCC')
    assert provenance.raster_sha256==hashlib.sha256(data).hexdigest()
    assert provenance.sources[0].id==42 and provenance.sources[0].data_path==SOURCE['data_path']


@pytest.mark.parametrize('files',[
    {'default.png':PNG},
    {'../default.png':PNG,'userdata.json':b'{}'},
    {'default.png':b'bad','userdata.json':b'{}'},
    {'default.png':PNG,'userdata.json':json.dumps({'sources':[{**SOURCE,'datetime':'2026-01-01T00:00:00Z'}]}).encode()},
    {'default.png':PNG,'userdata.json':json.dumps({'sources':[SOURCE,SOURCE]}).encode()},
    {'default.png':PNG,'userdata.json':b'not JSON'},
])
def test_untrustworthy_provenance_is_rejected(files):
    with pytest.raises(HTTPException) as raised:
        unpack_processing(response(files),'image/png','sentinel-2-l2a',START,END,'leastCC')
    assert raised.value.status_code==502


@pytest.mark.parametrize('evalscript',[EVALSCRIPT,*INDEX_EVALSCRIPTS.values(),SAR_EVALSCRIPT])
def test_tile_renderer_selects_first_valid_sample_and_only_records_used_source(evalscript):
    program=with_provenance(evalscript)+'''
const assert=require('node:assert/strict');
const sample={B02:.1,B03:.2,B04:.15,B08:.4,B11:.3,VV:.1,VH:.03,dataMask:1,SCL:4};
const tiles=[{shId:1,date:'2025-02-02',dataPath:'source-1'},{shId:2,date:'2025-02-02',dataPath:'source-2'},{shId:3,date:'2025-02-02',dataPath:'source-3'}];
assert.equal(setup().mosaicking,'TILE');
assert.deepEqual(evaluatePixel([{...sample,dataMask:0},sample,sample],{tiles}),renderSample(sample));
assert.deepEqual(evaluatePixel([],{tiles:[]}),Array(setup().output.bands).fill(0));
const metadata={};updateOutputMetadata({tiles},{},metadata);
assert.deepEqual(metadata.userData.sources,[{id:2,datetime:'2025-02-02',data_path:'source-2',cloud_cover:null}]);
'''
    subprocess.run(['node','-e',program],check=True,capture_output=True)


def test_cached_scene_must_match_current_date_cloud_collection_and_location():
    async def create(): return CDSEClient(Settings())
    client=asyncio.run(create());scene=Scene(id='reference',datetime=START,cloud_cover=3,bbox=[1,1,1.2,1.2]);client._remember([scene])
    params=ImageRequest(west=1,south=1,east=1.1,north=1.1,date_from='2025-02-01',date_to='2025-02-03')
    assert client.cached_scene(scene.id,params)==scene
    assert client.cached_scene(scene.id,params,'sentinel-1-grd') is None
    assert client.cached_scene(scene.id,params.model_copy(update={'max_cloud_cover':0})) is None
    assert client.cached_scene(scene.id,params.model_copy(update={'date_from':END.date()})) is None
    assert client.cached_scene(scene.id,params.model_copy(update={'west':2,'east':2.1})) is None


def test_sentinel2_pilot_confusion_counts_false_positives_and_false_negatives():
    import importlib.util
    from pathlib import Path
    path=Path(__file__).resolve().parents[2]/'scripts/evaluate_sentinel2.py'
    spec=importlib.util.spec_from_file_location('evaluate_sentinel2',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    matrix=module.confusion(np.array([0,1,2,3]),np.array([0,0,2,3]));result=module.metrics(matrix)
    assert result['pixel_accuracy']==.75 and result['class_iou']['artificial_surface']==0
    assert result['mean_iou']==.625
    assert module.TRUTH_MAP[1]==module.MODEL_MAP[3]==3
    assert module.TRUTH_MAP[2]==module.MODEL_MAP[1]==module.MODEL_MAP[4]==1


@pytest.mark.parametrize('sar',[False,True])
def test_processing_request_fetches_raster_and_used_tile_metadata_together(sar):
    calls=[]
    def reply(request):
        body=json.loads(request.content);calls.append(body)
        assert request.headers['accept']=='multipart/mixed'
        assert [item['identifier'] for item in body['output']['responses']]==['default','userdata']
        assert 'mosaicking:"TILE"' in body['evalscript'] and 'usedSources' in body['evalscript']
        assert body['input']['data'][0]['type']==('sentinel-1-grd' if sar else 'sentinel-2-l2a')
        return response(multipart=True)
    async def run():
        client=CDSEClient(Settings());client._token='fixture'
        import time
        client._expires_at=time.monotonic()+3600
        params=ImageRequest(west=1,south=1,east=1.1,north=1.1,date_from='2025-02-01',date_to='2025-02-03')
        scene=Scene(id='catalogue-reference',datetime=START,cloud_cover=2,bbox=params.bbox,collection='sentinel-1-grd' if sar else 'sentinel-2-l2a')
        return await (client.sar_image(params,scene) if sar else client.image(params,scene))
    real_client=httpx.AsyncClient
    with patch('app.cdse.httpx.AsyncClient',side_effect=lambda **kwargs:real_client(transport=httpx.MockTransport(reply),**kwargs)), \
            patch('app.cdse.unpack_processing',side_effect=lambda r,*a:unpack_processing(r,'image/png',*a[1:])), \
            patch('app.cdse.enhance_true_color',side_effect=lambda d:d):
        data,provenance=asyncio.run(run())
    if not sar:
        processing=calls[0]['input']['data'][0]['processing']
        assert processing=={'upsampling':'BICUBIC','downsampling':'BICUBIC'}
        assert calls[0]['output']['responses'][0]['format']['type']=='image/tiff'
    assert len(calls)==1 and data==PNG and provenance.sources[0].id==42


def test_cdse_multipart_parts_need_no_filenames():
    data,provenance=unpack_processing(response(multipart=True,unnamed=True),'image/png','sentinel-2-l2a',START,END,'leastCC')
    assert data==PNG and provenance.sources[0].id==42


def test_fill_window_spans_nearby_dates_inside_requested_period():
    from app.cdse import fill_window
    request=ImageRequest(west=78.9,south=22.3,east=79.7,north=23.0,date_from='2025-01-01',date_to='2025-03-31')
    scene=type('S',(),{'datetime':datetime(2025,1,10,5,30,tzinfo=timezone.utc)})()
    start,end=fill_window(request,scene,30)
    assert start==datetime(2025,1,1,tzinfo=timezone.utc)  # clipped to request start
    assert end==datetime(2025,2,10,tzinfo=timezone.utc)
    assert start<=scene.datetime<end
