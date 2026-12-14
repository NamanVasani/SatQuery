import hashlib

import pytest
from fastapi import HTTPException

from app import caption
from rasters import raster


def test_caption_has_distinct_model_and_input_provenance(monkeypatch):
    data = raster(80)
    assert caption.predict(caption.image_features(data))
    monkeypatch.setattr(caption, "predict", lambda features: "Green areas surround a road.")
    result = caption.caption_image(data)
    assert result["caption_image_sha256"] == hashlib.sha256(data).hexdigest()
    assert result["caption_model_sha256"] == "b4165d43cfcbcf98b67a8f33787c1137545024dae3c00807eba69733bad64104"
    assert result["caption_hypothesis"]
    assert "unverified" in result["caption_limitations"][0]


def test_corrupted_caption_export_is_rejected(monkeypatch, tmp_path):
    caption.model.cache_clear()
    monkeypatch.setattr(caption, "DIRECTORY", tmp_path)
    (tmp_path / "caption.json").write_text("{}")
    with pytest.raises(HTTPException, match="503"):
        caption.model()
    caption.model.cache_clear()


def test_caption_cannot_invent_acquisition_source_or_date(monkeypatch):
    monkeypatch.setattr(caption, "predict", lambda features: "Sourced from GoogleEarth in 2020. Green areas surround a road.")
    result=caption.caption_image(raster(80))
    assert result["caption_hypothesis"]=="Green areas surround a road."
    monkeypatch.setattr(caption, "predict", lambda features: "The image was acquired in 2020.")
    with pytest.raises(HTTPException, match="422"):
        caption.caption_image(raster(80))
