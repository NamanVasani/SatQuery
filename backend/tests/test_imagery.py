import io

import numpy as np
from PIL import Image

from app.imagery import enhance_true_color, metres_per_pixel, sharpen_png, stretch_rgb




def test_dark_scene_is_stretched_to_full_range():
    rng = np.random.default_rng(1)
    rgb = rng.uniform(0.01, 0.06, (64, 64, 3)).astype("float32")  # water/forest: dark reflectance
    out = stretch_rgb(rgb, np.ones((64, 64), bool))
    assert out.max() >= 180 and out.min() <= 15  # far brighter than the old fixed gain (max ~59)


def test_bright_desert_is_not_washed_out():
    rng = np.random.default_rng(2)
    rgb = rng.uniform(0.30, 0.55, (64, 64, 3)).astype("float32")  # old fixed gain x3 clipped all of this
    out = stretch_rgb(rgb, np.ones((64, 64), bool))
    assert (out == 255).mean() < 0.02
    assert out.std() > 30  # texture survives


def test_colours_keep_their_balance_and_nodata_stays_black():
    rgb = np.zeros((10, 10, 3), "float32")
    rgb[..., 0], rgb[..., 1], rgb[..., 2] = 0.10, 0.15, 0.05  # vegetation: green strongest
    rgb[:5] += np.linspace(0, 0.1, 5)[:, None, None]
    valid = np.ones((10, 10), bool); valid[0, 0] = False
    out = stretch_rgb(rgb, valid).astype(int)
    assert (out[1:, 1:, 1] >= out[1:, 1:, 0]).all() and (out[1:, 1:, 0] >= out[1:, 1:, 2]).all()
    assert out[0, 0].tolist() == [0, 0, 0]


def test_enhance_reads_16bit_tiff_and_returns_8bit_rgba():
    from rasterio.io import MemoryFile
    rng = np.random.default_rng(3)
    stack = np.stack([rng.integers(200, 900, (32, 32)) for _ in range(3)] + [np.ones((32, 32))]).astype("uint16")
    stack[3, :4, :4] = 0
    with MemoryFile() as memory:
        with memory.open(driver="GTiff", width=32, height=32, count=4, dtype="uint16") as dataset:
            dataset.write(stack)
        tiff = memory.read()
    out = Image.open(io.BytesIO(enhance_true_color(tiff)))
    assert out.mode == "RGBA" and out.size == (32, 32)
    pixels = np.asarray(out)
    assert pixels[0, 0, 3] == 0 and pixels[10, 10, 3] == 255
    assert pixels[4:, 4:, :3].max() > 180  # stretched, not the old dim range


def test_sharpen_keeps_size_and_alpha():
    image = Image.new("RGBA", (16, 16), (10, 120, 40, 255)); image.putpixel((0, 0), (0, 0, 0, 0))
    buffer = io.BytesIO(); image.save(buffer, format="PNG")
    out = Image.open(io.BytesIO(sharpen_png(buffer.getvalue())))
    assert out.size == (16, 16) and out.getpixel((0, 0))[3] == 0


def test_metres_per_pixel():
    assert round(metres_per_pixel([77.0, 28.5, 77.1, 28.6], 1024)) == 10
