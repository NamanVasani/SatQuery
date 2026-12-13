"""Built-up measurement for dense cities vs deserts and fields, short plain answers, Full HD upload pictures.

Real-data check (Dec 2026, 25 boxes against ESA WorldCover 2021 built-up share): the old NDBI rule read
Surat 2 km as about 29% built-up (WorldCover 73%); the texture rule reads about 70%, and deserts stay near 0%.
"""

import base64
import re

import numpy as np
import pytest
from rasterio.io import MemoryFile

from app.landcover import full_hd, png_data_uri
from app.optical_questions import QUESTIONS, built_up_mask, limitations, measure_bands

BANDS = ("B02", "B03", "B04", "B08", "B11")
ROOF = (0.10, 0.11, 0.13, 0.17, 0.21)
RED_ROOF = (0.08, 0.10, 0.12, 0.16, 0.22)  # reddish-brown Indian roof, red/blue 1.5
SHADOW = (0.04, 0.045, 0.05, 0.07, 0.08)
SAND = (0.12, 0.17, 0.22, 0.27, 0.35)  # red/blue 1.8
DARK_SAND = tuple(v * 0.8 for v in SAND)  # dune shade
PLOUGHED = (0.09, 0.12, 0.14, 0.20, 0.27)
CROP = (0.03, 0.07, 0.04, 0.40, 0.20)
JARGON = re.compile(r"NDVI|NDBI|NDWI|MNDWI|NDMI|BSI|index|threshold|colour bands|clear pixels|clear area|B0\d|B11")


def pattern(a, b, size=60, block=2):
    rows, cols = np.indices((size, size))
    first = (rows // block + cols // block) % 2 == 0
    out = {band: np.where(first, a[i], b[i]).astype("float32") for i, band in enumerate(BANDS)}
    return out, np.ones((size, size), dtype=bool)


@pytest.mark.parametrize("roof", [ROOF, RED_ROOF])
def test_dense_city_with_grey_or_reddish_roofs_is_built_up(roof):
    bands, mask = pattern(roof, SHADOW)
    stats, answer = measure_bands("built_up", bands, mask)
    assert stats.target_fraction > 0.9
    assert "Note" not in answer


def test_window_follows_ground_size_not_pixels():
    # Same 20 m roofs drawn at 2 m pixels (10-pixel blocks) on a bigger picture.
    bands, mask = pattern(RED_ROOF, SHADOW, size=200, block=10)
    built, _ = built_up_mask(bands, pixel_m=2.0)
    assert built.mean() > 0.9


@pytest.mark.parametrize(
    "first, second",
    [(SAND, SAND), (SAND, DARK_SAND), (PLOUGHED, PLOUGHED)],
    ids=["flat desert", "dunes with shade", "ploughed field"],
)
def test_deserts_and_fields_are_not_built_up(first, second):
    bands, mask = pattern(first, second)
    stats, _ = measure_bands("built_up", bands, mask)
    assert stats.target_fraction == 0


def test_desert_answer_has_one_short_note():
    stats, answer = measure_bands("built_up", *pattern(SAND, DARK_SAND))
    assert stats.secondary_fraction == 1
    assert answer.count("Note") == 1 and len(answer) < 200


@pytest.mark.parametrize("question_id", sorted(set(QUESTIONS) - {"vegetation", "surface_water"}))
def test_optical_answers_are_short_and_plain(question_id):
    bands, mask = pattern(CROP, ROOF)
    _, answer = measure_bands(question_id, bands, mask)
    assert len(answer) <= 200, answer
    assert answer.count(".") <= 3
    assert not JARGON.search(answer), answer
    assert not JARGON.search(" ".join(limitations(question_id)))


def test_city_trees_are_not_counted_as_patchy_vegetation():
    # Dense city with street trees: busy, NDVI about 0.25 on half the pixels.
    tree_roof = (0.07, 0.09, 0.09, 0.16, 0.18)
    bands, mask = pattern(tree_roof, SHADOW)
    stats, _ = measure_bands("dense_vegetation", bands, mask)
    assert stats.secondary_fraction < 0.1


def _size(uri):
    with MemoryFile(base64.b64decode(uri.split(",", 1)[1])) as memory, memory.open() as dataset:
        return dataset.width, dataset.height, dataset.read()


def test_upload_pictures_are_full_hd():
    small = np.zeros((4, 512, 512), dtype="uint8")
    small[0, :256] = 200
    small[3] = 255
    width, height, data = _size(png_data_uri(small))
    assert (width, height) == (1920, 1920)
    assert set(np.unique(data[0])) == {0, 200}  # class maps keep exact colours
    width, height, _ = _size(png_data_uri(np.zeros((3, 256, 512), dtype="uint8"), smooth=True))
    assert (width, height) == (1920, 960)
    big = np.zeros((3, 2000, 2000), dtype="uint8")
    assert full_hd(big) is big
