"""Make rendered satellite pictures clear: adaptive contrast stretch and light sharpening.

Sentinel Hub returns true colour as 16-bit reflectance (x10000). A fixed gain
washes out bright deserts and leaves water and forest dark, so each picture is
stretched between its own 1st and 99.5th percentiles (one stretch for all three
bands, so colours stay natural), brightened with a gentle gamma and lightly
sharpened. Pixels without data stay transparent.
"""

import io

import numpy as np
from PIL import Image, ImageFilter

LOW_PERCENTILE = 1.0
HIGH_PERCENTILE = 99.5
GAMMA = 0.8
# Never stretch harder than this (very uniform scenes would turn into noise).
MIN_SPAN = 0.06
MIN_HIGH = 0.08


def stretch_rgb(rgb: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Map reflectance (H, W, 3; 0..1 or more) to 0..255 using a shared percentile stretch."""
    rgb = np.nan_to_num(rgb.astype("float32"), nan=0.0, posinf=0.0, neginf=0.0)
    if valid.sum() < 16:
        low, high = 0.0, 0.3
    else:
        pixels = rgb[valid]
        low = float(np.percentile(pixels.min(axis=1), LOW_PERCENTILE))
        high = float(np.percentile(pixels.max(axis=1), HIGH_PERCENTILE))
        high = max(high, MIN_HIGH, low + MIN_SPAN)
        low = max(0.0, min(low, high - MIN_SPAN))
    scaled = np.clip((rgb - low) / (high - low), 0.0, 1.0) ** GAMMA
    out = (scaled * 255.0 + 0.5).astype("uint8")
    out[~valid] = 0
    return out


def sharpen(image: Image.Image) -> Image.Image:
    """Light unsharp mask: crisper roads and field edges without halos."""
    return image.filter(ImageFilter.UnsharpMask(radius=1.2, percent=70, threshold=2))


def enhance_true_color(tiff: bytes) -> bytes:
    """Turn a 16-bit reflectance GeoTIFF (R, G, B x10000 + data mask) into a clear 8-bit RGBA PNG.

    (Pillow reduces 16-bit colour PNGs to 8 bits, so the provider sends TIFF and rasterio reads it.)
    """
    from rasterio.io import MemoryFile

    with MemoryFile(tiff) as memory, memory.open() as dataset:
        if dataset.count < 4:
            raise ValueError("Expected RGB + data mask")
        bands = dataset.read().astype("float32")
    rgb = np.moveaxis(bands[:3], 0, -1) / 10000.0
    valid = bands[3] > 0
    out = stretch_rgb(rgb, valid)
    picture = sharpen(Image.fromarray(out, "RGB"))
    alpha = Image.fromarray(np.where(valid, 255, 0).astype("uint8"), "L")
    picture.putalpha(alpha)
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def sharpen_png(png: bytes) -> bytes:
    """Lightly sharpen an 8-bit colour picture (highlight maps), keeping its alpha."""
    with Image.open(io.BytesIO(png)) as source:
        source.load()
        image = source.convert("RGBA")
    alpha = image.getchannel("A")
    picture = sharpen(image.convert("RGB"))
    picture.putalpha(alpha)
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def metres_per_pixel(bbox: list[float], width: int) -> float:
    """Ground size of one output pixel (east-west), in metres."""
    west, south, east, north = bbox
    mid = np.radians((south + north) / 2)
    return abs(east - west) * 111_320 * float(np.cos(mid)) / width
