"""Prepare traceable CDSE calibrated inputs for the upload adapter; no private-data claim."""
import asyncio
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from rasterio.io import MemoryFile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
from app.cdse import CDSEClient, SAR_EVALSCRIPT
from app.config import Settings
from app.models import ImageRequest


def masked_geotiff(data, bands, mask_band, reflectance=False):
    with MemoryFile(data) as memory,memory.open() as source:
        values=source.read(bands).astype("float32")
        valid=(source.read(mask_band)==1) & np.isfinite(values).all(0)
        if reflectance:valid &= ((values>=0)&(values<=1)).all(0)
        values[:,~valid]=np.nan
        with MemoryFile() as output:
            with output.open(driver="GTiff",width=source.width,height=source.height,count=len(bands),dtype="float32",crs=source.crs,transform=source.transform,nodata=float("nan")) as target:
                target.write(values)
            return output.read(),int(valid.sum())


async def main():
    output=ROOT/"qa-output/live-upload-fusion";output.mkdir(parents=True,exist_ok=True)
    request=ImageRequest(west=72.57,south=23.02,east=72.58,north=23.03,date_from="2025-01-01",date_to="2025-03-31",max_cloud_cover=30,width=256,height=256)
    client=CDSEClient(Settings(_env_file=(ROOT/"backend/.env",ROOT/"backend/API_KEY.env")))
    optical,radar=await asyncio.gather(client.search(request),client.search_sar(request))
    candidates=[(abs((o.datetime-r.datetime).total_seconds()),o,r) for o in optical for r in radar]
    assert candidates,"No optical/SAR observations"
    gap,o,r=min(candidates,key=lambda pair:pair[0]);assert gap<=3*86400
    optical_result,sar_result=await asyncio.gather(client.multispectral_data(request,o),client._process_sar(request,r,SAR_EVALSCRIPT,"image/tiff"))
    provenance={"scope":"Real CDSE Sentinel-2/Sentinel-1 adapter inputs, not private Cartosat/RISAT evaluation", "request":request.model_dump(mode="json"),"sources":{}}
    for role,(raw,source),bands,mask_band,reflectance in (("optical",optical_result,[2,4],7,True),("sar",sar_result,[1,2],3,False)):
        assert hashlib.sha256(raw).hexdigest()==source.raster_sha256
        prepared,valid=masked_geotiff(raw,bands,mask_band,reflectance)
        (output/f"{role}-source.tif").write_bytes(raw);(output/f"{role}.tif").write_bytes(prepared)
        provenance["sources"][role]={"raw_sha256":hashlib.sha256(raw).hexdigest(),"upload_sha256":hashlib.sha256(prepared).hexdigest(),"provider":source.model_dump(mode="json"),
            "raw_to_upload_band_map":bands,"provider_valid_mask_band":mask_band,"prepared_valid_pixels":valid,
            "preprocessing":"Copy selected calibrated bands unchanged; provider mask/nonfinite values excluded with NaN nodata; optical samples outside [0,1] excluded, never clipped"}
    metadata=dict(green_band=1,nir_band=2,sar_band=1,optical_units="reflectance_0_1",sar_units="db",polarization="VV",backscatter_quantity="gamma0",
        optical_sensor="Sentinel-2 MSI L2A B03/B08",sar_sensor="Sentinel-1 GRD IW terrain gamma0",optical_acquired_at=o.datetime.isoformat(),sar_acquired_at=r.datetime.isoformat(),
        calibration_reference="CDSE Sentinel Hub S2 L2A reflectance; S1 GAMMA0_TERRAIN with 10*log10(power); exact source rasters and contributing acquisitions in provenance.json")
    (output/"metadata.json").write_text(json.dumps(metadata,indent=2));(output/"provenance.json").write_text(json.dumps(provenance,indent=2))
    print(json.dumps({"scope":provenance["scope"],"gap_hours":gap/3600,"sources":{key:row["upload_sha256"] for key,row in provenance["sources"].items()}}))


if __name__=="__main__":asyncio.run(main())
