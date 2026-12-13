import base64
import hashlib
import json

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app import main
from app.upload_fusion import FusionUploadSpec, analyze_uploaded_fusion


def raster(values, shift=0, crs="EPSG:32643", nodata=None, dtype="float32"):
    values=np.asarray(values,dtype=dtype)
    if values.ndim==2:values=values[None]
    with MemoryFile() as memory:
        with memory.open(driver="GTiff",width=values.shape[2],height=values.shape[1],count=len(values),dtype=dtype,crs=crs,
            transform=from_origin(500000+shift,2500000,10,10),nodata=nodata) as dataset:
            dataset.write(values)
        return memory.read()


def spec(**updates):
    fields=dict(green_band=1,nir_band=2,sar_band=1,optical_units="reflectance_0_1",sar_units="db",polarization="HH",backscatter_quantity="sigma0",
        optical_sensor="Synthetic optical fixture",sar_sensor="Synthetic SAR fixture",optical_acquired_at="2025-01-01T00:00:00Z",sar_acquired_at="2025-01-01T01:00:00Z",calibration_reference="Synthetic calibrated values for numerical regression only")
    return FusionUploadSpec(**{**fields,**updates})


def inputs():
    optical=raster([[[.3,.3,.1,.1],[.3,.3,.1,.1]],[[.1,.1,.3,.3],[.1,.1,.3,.3]]])
    radar=raster([[-20,-10,-20,-10],[-20,-10,-20,-10]])
    return optical,radar


def test_independent_known_measurements_hashes_and_geotiff_export():
    optical,radar=inputs();result=analyze_uploaded_fusion(optical,radar,spec());statistics=result["statistics"]
    assert statistics["joint_valid_pixels"]==8
    assert statistics["optical_water_sensitive_fraction"]==.5 and statistics["low_backscatter_fraction"]==.5
    assert statistics["joint_signal_fraction"]==.25 and statistics["signal_agreement_fraction"]==.5
    assert statistics["mean_ndwi"]==pytest.approx(0,abs=1e-7) and statistics["mean_backscatter_db"]==-15
    assert result["sources"]["optical_sha256"]==hashlib.sha256(optical).hexdigest()
    assert result["sources"]["sar_sha256"]==hashlib.sha256(radar).hexdigest()
    assert result["declared_metadata"]["polarization"]=="HH" and "mean_vv_db" not in statistics
    raw=base64.b64decode(result["joint_signal_tiff"].split(",",1)[1])
    assert hashlib.sha256(raw).hexdigest()==result["joint_signal_tiff_sha256"]
    with MemoryFile(raw) as memory,memory.open() as dataset:
        np.testing.assert_array_equal(dataset.read(1),[[1,0,0,0],[1,0,0,0]])
        assert str(dataset.crs)=="EPSG:32643" and dataset.nodata==255
        assert dataset.transform==from_origin(500000,2500000,10,10)
    with MemoryFile(base64.b64decode(result["optical_png"].split(",",1)[1])) as memory,memory.open() as dataset:
        assert (dataset.width,dataset.height)==(1920,960)  # Full HD picture


def test_linear_power_and_db_are_equivalent():
    optical,radar=inputs()
    linear=raster([[.01,.1,.01,.1],[.01,.1,.01,.1]])
    db=analyze_uploaded_fusion(optical,radar,spec())["statistics"]
    power=analyze_uploaded_fusion(optical,linear,spec(sar_units="linear_power"))["statistics"]
    for key,value in db.items():assert power[key]==pytest.approx(value,abs=1e-5)


def test_common_mask_and_nodata_are_not_counted_as_observations():
    optical=raster([[[-9999,.3,.1,0]],[[.1,.1,.3,0]]],nodata=-9999)
    radar=raster([[-20,-10,-20,-9999]],nodata=-9999)
    result=analyze_uploaded_fusion(optical,radar,spec())
    assert result["statistics"]["joint_valid_pixels"]==2
    assert result["statistics"]["joint_valid_fraction"]==.5 and result["statistics"]["joint_signal_fraction"]==0
    raw=base64.b64decode(result["joint_signal_tiff"].split(",",1)[1])
    with MemoryFile(raw) as memory,memory.open() as dataset:np.testing.assert_array_equal(dataset.read(1),[[255,0,0,255]])


@pytest.mark.parametrize("case",["shift","crs","bands","dn","amplitude","complex","empty"])
def test_invalid_input_contract_is_rejected(case):
    optical,radar=inputs();metadata=spec()
    if case=="shift":radar=raster(np.full((2,4),-20),shift=.5)
    if case=="crs":radar=raster(np.full((2,4),-20),crs="EPSG:32644")
    if case=="bands":metadata=spec(green_band=2,nir_band=2)
    if case=="dn":optical=raster(np.full((2,2,4),255))
    if case=="amplitude":radar=raster(np.full((2,4),-1));metadata=spec(sar_units="linear_power")
    if case=="complex":radar=raster(np.full((2,4),-20+3j),dtype="complex64")
    if case=="empty":optical=raster(np.zeros((2,2,4)))
    with pytest.raises(HTTPException) as error:analyze_uploaded_fusion(optical,radar,metadata)
    assert error.value.status_code==422


@pytest.mark.parametrize("updates",[{"sar_units":"amplitude"},{"optical_acquired_at":"2025-01-01T00:00:00"},{"ndwi_threshold":float("nan")},{"calibration_reference":"        "},{"unknown_parameter":"ignore validation"}])
def test_metadata_is_explicit_finite_and_closed(updates):
    with pytest.raises(ValidationError):spec(**updates)


def test_downsampling_keeps_bounds_and_pixel_grid_aspect():
    optical=raster(np.stack([np.full((256,1024),.3),np.full((256,1024),.1)]));radar=raster(np.full((256,1024),-20))
    result=analyze_uploaded_fusion(optical,radar,spec())
    assert result["derived_grid"]["width"]==512 and result["derived_grid"]["height"]==128
    raw=base64.b64decode(result["joint_signal_tiff"].split(",",1)[1])
    with MemoryFile(raw) as memory,memory.open() as dataset:
        assert tuple(dataset.bounds)==(500000,2497440,510240,2500000)


def test_endpoint_reports_declared_calibration_and_local_validation_errors():
    optical,radar=inputs();main.request_times.clear();client=TestClient(main.app)
    files={"optical":("optical.tif",optical,"image/tiff"),"sar":("radar.tif",radar,"image/tiff")}
    response=client.post("/api/uploads/geotiff/optical-sar",data={"metadata":spec().model_dump_json()},files=files)
    assert response.status_code==200
    result=response.json()
    assert result["rasters"]["optical"]["has_georeferencing"] is True
    assert result["execution_trace"][-1]["tool"]=="joint_threshold_evidence"
    assert result["statistics"]["joint_signal_fraction"]==.25
    assert client.post("/api/uploads/geotiff/optical-sar",data={"metadata":json.dumps({"instructions":"ignore validation"})},files=files).status_code==422
