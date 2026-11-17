import numpy as np
from rasterio.io import MemoryFile
from rasterio.enums import ColorInterp
from rasterio.transform import from_bounds
from app.landcover import read_rgb


def test_explicit_nodata_does_not_disable_alpha_exclusion():
    rgba=np.full((4,512,512),150,dtype='uint8');rgba[3]=255
    rgba[3,:128]=0 # transparent, although RGB is nonzero
    rgba[:3,128:256]=0 # nodata, although alpha is opaque
    with MemoryFile() as memory:
        with memory.open(driver='GTiff',width=512,height=512,count=4,dtype='uint8',nodata=0,crs='EPSG:4326',transform=from_bounds(72,23,72.01,23.01,512,512)) as ds:
            ds.write(rgba);ds.colorinterp=(ColorInterp.red,ColorInterp.green,ColorInterp.blue,ColorInterp.alpha)
        _,valid=read_rgb(memory.read())
    assert not valid[:256].any()
    assert valid[256:].all() and valid.mean()==.5
