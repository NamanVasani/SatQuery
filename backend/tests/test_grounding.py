import numpy as np
import pytest
from fastapi import HTTPException
from app.grounding import target_class, ground_mask
from app.landcover import png_data_uri


def test_text_grounding_and_geographic_union_bounds():
    assert target_class("Highlight the water body") == "water"
    assert target_class("Describe this scene") is None
    with pytest.raises(HTTPException):
        target_class("Highlight water and buildings")
    rgba=np.zeros((4,2,2),dtype="uint8"); rgba[3]=255; rgba[:3,0,1]=[1,2,3]
    result=ground_mask(png_data_uri(rgba),[{"label":"water","color":"#010203"}],"water",[10,20,12,22])
    assert result["grounding_fraction"]==.25
    assert result["grounding_pixel_bounds"]==[960,0,1920,960]  # on the Full HD mask
    assert result["grounding_wgs84_bounds"]==[11,21,12,22]


def test_empty_grounding_is_an_empty_mask_not_an_object_box():
    rgba=np.zeros((4,2,2),dtype="uint8"); rgba[3]=255
    result=ground_mask(png_data_uri(rgba),[{"label":"water","color":"#010203"}],"water",None)
    assert result["grounding_pixel_bounds"] is None and result["grounding_fraction"]==0
