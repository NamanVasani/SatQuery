"""One pinned local aerial land-cover model; satellite predictions are experimental."""

import base64
import hashlib
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import HTTPException
from rasterio.enums import ColorInterp, Resampling
from rasterio.io import MemoryFile
from rasterio import Env

MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "landcover.onnx"
MODEL_SHA256 = "3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4"
MODEL_SOURCE = "https://github.com/PUTvision/qgis-plugin-deepness/tree/71d01437097dd6eba6f610a02077ed99261ae574/examples/deeplabv3_segmentation_landcover"
MODEL_URL = "https://raw.githubusercontent.com/PUTvision/qgis-plugin-deepness/71d01437097dd6eba6f610a02077ed99261ae574/examples/deeplabv3_segmentation_landcover/deeplabv3_landcover_4c.onnx"
CLASS_NAMES = ("background", "building", "woodland", "water", "road")
CLASS_TITLES = {
    "background": "Other / background",
    "building": "Buildings",
    "woodland": "Woodland",
    "water": "Water",
    "road": "Roads",
}
PALETTE = np.array(
    [[92, 104, 112], [239, 159, 67], [87, 171, 97], [75, 152, 224], [208, 201, 173]], dtype="uint8"
)
LIMITATIONS = [
    "Predictions come from a pretrained DeepLabV3+ model, not verified ground truth or individual-object counts.",
    "Training used 25–50 cm LandCover.ai aerial imagery. Sentinel-2 results are experimental; a small human-labelled 10 m pilot showed poor generalization, not reliable satellite mapping accuracy.",
    "Inputs are sampled to 512×512 RGB pixels (pictures are enlarged to 1920 px for display, not sharper than the source); resampling, cloud, shadows, season, and geographic differences can affect predictions.",
    "Upstream code/model repository: Apache-2.0; LandCover.ai training/evaluation data: CC BY-NC-SA 4.0.",
]


@lru_cache(maxsize=1)
def model_session():
    """Load and cache the land-cover ONNX model session."""
    if not MODEL_PATH.is_file():
        raise HTTPException(
            503,
            "Land-cover estimates are not available on this server right now (the model files are missing or damaged). The other analyses still work.",
        )
    if hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest() != MODEL_SHA256:
        raise HTTPException(
            503,
            "Land-cover estimates are not available on this server right now (the model files are missing or damaged). The other analyses still work.",
        )
    try:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        return ort.InferenceSession(str(MODEL_PATH), sess_options=options, providers=["CPUExecutionProvider"])
    except Exception as exc:
        raise HTTPException(
            503,
            "Land-cover estimates are not available on this server right now (the model files are missing or damaged). The other analyses still work.",
        ) from exc


def read_rgb(data: bytes):
    """Read an image into an RGB array and a valid-pixel mask."""
    try:
        with Env(GDAL_CACHEMAX=64 * 1024 * 1024), MemoryFile(data) as memory, memory.open() as dataset:
            if dataset.count not in (3, 4) or any(dtype != "uint8" for dtype in dataset.dtypes):
                raise HTTPException(
                    422,
                    "Land-cover analysis requires an 8-bit RGB image with three colour bands and optional alpha. Convert multispectral or reflectance rasters to RGB first.",
                )
            if dataset.colorinterp[:3] != (ColorInterp.red, ColorInterp.green, ColorInterp.blue) or (
                dataset.count == 4 and dataset.colorinterp[3] != ColorInterp.alpha
            ):
                raise HTTPException(
                    422,
                    "Band metadata must identify red, green, blue in that order, with optional alpha. Convert or assign RGB band identities before analysis.",
                )
            if dataset.width * dataset.height > 100_000_000 or max(dataset.width, dataset.height) > 20_000:
                raise HTTPException(422, "Raster dimensions exceed safe limits")
            if max(h * w for h, w in dataset.block_shapes) * dataset.count > 64 * 1024 * 1024:
                raise HTTPException(
                    422,
                    "Raster blocks exceed the safe decompression limit. Retile this GeoTIFF before analysis.",
                )
            rgb = dataset.read((1, 2, 3), out_shape=(3, 512, 512), resampling=Resampling.bilinear)
            valid = dataset.read_masks((1, 2, 3), out_shape=(3, 512, 512), resampling=Resampling.nearest).all(
                axis=0
            )
            # GDAL lets an explicit nodata value shadow the alpha mask. Both
            # are required: transparent pixels must never become observations.
            if dataset.count == 4:
                valid &= dataset.read(4, out_shape=(512, 512), resampling=Resampling.nearest) > 0
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "The RGB raster is corrupt or unsupported.") from exc
    if not valid.any():
        raise HTTPException(422, "The RGB raster contains no valid pixels.")
    return rgb, valid


# Owner rule: every output picture is Full HD (longest edge 1920 px). Smaller rasters are enlarged for
# display only; measurements still use the sampled grid stated in each result's notes.
OUTPUT_SIZE = 1920


def full_hd(channels: np.ndarray, smooth: bool = False, size: int = OUTPUT_SIZE) -> np.ndarray:
    """Enlarge a (bands, rows, cols) uint8 picture so its longest edge is `size` pixels.

    Class maps and masks keep hard edges (nearest); photos use smooth resampling. The last band of a
    4-band picture (transparency) always stays hard-edged.
    """
    from PIL import Image

    height, width = channels.shape[1], channels.shape[2]
    if max(height, width) >= size:
        return channels
    scale = size / max(height, width)
    target = (max(1, round(width * scale)), max(1, round(height * scale)))
    out = []
    for index, band in enumerate(channels):
        hard = not smooth or (channels.shape[0] == 4 and index == 3)
        method = Image.Resampling.NEAREST if hard else Image.Resampling.LANCZOS
        out.append(
            np.asarray(Image.fromarray(np.ascontiguousarray(band, dtype="uint8")).resize(target, method))
        )
    return np.stack(out)


def png_data_uri(channels: np.ndarray, smooth: bool = False) -> str:
    """Encode an RGB(A) array as a Full HD PNG data URI (see full_hd)."""
    channels = full_hd(channels, smooth)
    with MemoryFile() as memory:
        with memory.open(
            driver="PNG",
            width=channels.shape[2],
            height=channels.shape[1],
            count=channels.shape[0],
            dtype="uint8",
        ) as dataset:
            dataset.write(channels)
        return "data:image/png;base64," + base64.b64encode(memory.read()).decode("ascii")


def predict_labels(rgb: np.ndarray) -> np.ndarray:
    """Predict a land-cover class for every pixel."""
    inputs = np.ascontiguousarray(rgb[None], dtype="float32") / 255.0
    session = model_session()
    try:
        probabilities = session.run(None, {"input": inputs})[0]
    except Exception as exc:
        raise HTTPException(503, "The local land-cover model could not process this image.") from exc
    if probabilities.shape != (1, 5, 512, 512) or not np.isfinite(probabilities).all():
        raise HTTPException(502, "The land-cover model returned invalid predictions.")
    return probabilities[0].argmax(axis=0).astype("uint8")


def analyze_rgb(data: bytes) -> dict:
    """Classify an image's land cover and summarise the class shares."""
    rgb, valid = read_rgb(data)
    labels = predict_labels(rgb)
    counts = np.bincount(labels[valid], minlength=len(CLASS_NAMES))
    classes = [
        {
            "id": i,
            "label": name,
            "name": CLASS_TITLES[name],
            "fraction": round(float(counts[i] / valid.sum()), 4),
            "color": "#" + "".join(f"{value:02x}" for value in PALETTE[i]),
        }
        for i, name in enumerate(CLASS_NAMES)
    ]
    alpha = (valid.astype("uint8") * 255)[None]
    mask = PALETTE[labels].transpose(2, 0, 1)
    answer = (
        "Estimated land cover: "
        + ", ".join(f"{item['name']} {item['fraction'] * 100:.1f}%" for item in classes)
        + "."
    )
    preview_png = png_data_uri(np.concatenate((rgb, alpha)), smooth=True)
    mask_png = png_data_uri(np.concatenate((mask, alpha)))
    digest = lambda uri: hashlib.sha256(base64.b64decode(uri.split(",", 1)[1])).hexdigest()
    return {
        "answer": answer,
        "model": "DeepLabV3+ · LandCover.ai",
        "model_sha256": MODEL_SHA256,
        "model_source": MODEL_SOURCE,
        "classes": classes,
        "valid_fraction": round(float(valid.mean()), 4),
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "preview_png": preview_png,
        "preview_sha256": digest(preview_png),
        "mask_png": mask_png,
        "mask_sha256": digest(mask_png),
        "preprocessing": "RGB uint8, bilinear 512x512, float32 /255; preview and mask pictures are enlarged to 1920 px for display. Input source SHA256 hashes original bytes; preview and predicted mask are derived PNG artifacts with separate hashes.",
        "limitations": LIMITATIONS,
    }
