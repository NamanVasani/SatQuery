"""Sentinel-2 land cover (four classes). The live path uses the WorldCover-trained classifier in
landcover_s2; the frozen U-Net below is kept only for its reproducibility tests."""

import base64
import hashlib
import math
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import HTTPException
from rasterio.io import MemoryFile

from . import landcover_s2
from .landcover import png_data_uri

CHECKPOINT = Path(__file__).resolve().parents[1] / "validation/dynamicworld-20261107T0353Z/epoch-60.pt"
SHA256 = "314b40ceb09085d89e1a0a8d36180963146e94598f487791a1aa605aff7cbf3e"
ONNX_PATH = CHECKPOINT.parents[2] / "models/satellite-unet.onnx"
ONNX_SHA256 = "644b29f046b4398ffb4fbeb08fbb775c9f5df56d9410ffbbbd19c14e4f705b4d"
EXPORT_METADATA_SHA256 = "86b429d40facb737125bff14a8e8cb6409912bcfa54fb658cc516643a9b23439"
CLASSES = ("other_land", "artificial_surface", "woody_vegetation", "water")
# Plain names for people (the keys above stay as machine labels for grounding and saved reports).
CLASS_TITLES = {
    "other_land": "Other land (bare ground, grass, crops)",
    "artificial_surface": "Built-up",
    "woody_vegetation": "Trees and shrubs",
    "water": "Water",
}
PALETTE = np.array([[125, 112, 90], [239, 159, 67], [57, 151, 77], [45, 119, 210]], dtype="uint8")


def make_model():
    """Build the small U-Net used for multispectral analysis."""
    from torch import nn
    import torch

    def block(a, b):
        return nn.Sequential(
            nn.Conv2d(a, b, 3, padding=1),
            nn.GroupNorm(4, b),
            nn.ReLU(),
            nn.Conv2d(b, b, 3, padding=1),
            nn.GroupNorm(4, b),
            nn.ReLU(),
        )

    class UNet(nn.Module):
        def __init__(self):
            super().__init__()
            self.e1 = block(10, 16)
            self.e2 = block(16, 32)
            self.e3 = block(32, 64)
            self.d2 = block(96, 32)
            self.d1 = block(48, 16)
            self.out = nn.Conv2d(16, 4, 1)

        def forward(self, x):
            e1 = self.e1(x)
            e2 = self.e2(nn.functional.max_pool2d(e1, 2))
            e3 = self.e3(nn.functional.max_pool2d(e2, 2))
            d2 = self.d2(
                torch.cat(
                    [
                        nn.functional.interpolate(
                            e3, size=e2.shape[-2:], mode="bilinear", align_corners=False
                        ),
                        e2,
                    ],
                    1,
                )
            )
            d1 = self.d1(
                torch.cat(
                    [
                        nn.functional.interpolate(
                            d2, size=e1.shape[-2:], mode="bilinear", align_corners=False
                        ),
                        e1,
                    ],
                    1,
                )
            )
            return self.out(d1)

    return UNet()


@lru_cache(maxsize=1)
def load_model():
    """Load the verified PyTorch checkpoint once."""
    if not CHECKPOINT.is_file() or hashlib.sha256(CHECKPOINT.read_bytes()).hexdigest() != SHA256:
        raise HTTPException(503, "The qualified satellite checkpoint is missing or failed its hash check.")
    try:
        import torch

        torch.set_num_threads(2)
        saved = torch.load(CHECKPOINT, map_location="cpu", weights_only=True)
        model = make_model()
        model.load_state_dict(saved["state_dict"], strict=True)
        model.eval()
        mean, std = saved["mean"].numpy(), saved["std"].numpy()
        if (
            mean.shape != (9,)
            or std.shape != (9,)
            or not np.isfinite(mean).all()
            or not np.isfinite(std).all()
            or (std <= 0).any()
        ):
            raise ValueError("Invalid normalization")
        return model, mean, std
    except Exception as exc:
        raise HTTPException(503, "Satellite model runtime or checkpoint structure is incompatible.") from exc


def features(reflectance, clear, mean, std):
    """Turn band reflectances into model input features."""
    refl = np.clip(reflectance.astype("float32"), 0, 1)
    _, green, red, nir, swir, _ = refl

    def ratio(a, b):
        return np.divide(a - b, a + b, out=np.zeros_like(a), where=np.abs(a + b) > 1e-6)

    x = np.concatenate([refl, np.stack([ratio(nir, red), ratio(green, nir), ratio(swir, nir)])])
    return np.concatenate(
        [np.where(clear[None], (x - mean[:, None, None]) / std[:, None, None], 0), clear[None]]
    ).astype("float32")


@lru_cache(maxsize=1)
def onnx_model():
    """Load and cache the ONNX version of the satellite model."""
    import onnxruntime as ort

    try:
        if hashlib.sha256(ONNX_PATH.read_bytes()).hexdigest() != ONNX_SHA256:
            raise ValueError("ONNX hash mismatch")
        metadata_bytes = ONNX_PATH.with_suffix(".json").read_bytes()
        if hashlib.sha256(metadata_bytes).hexdigest() != EXPORT_METADATA_SHA256:
            raise ValueError("Normalization manifest hash mismatch")
        metadata = json.loads(metadata_bytes)
        if metadata["checkpoint_sha256"] != SHA256 or metadata["onnx_sha256"] != ONNX_SHA256:
            raise ValueError("Export provenance mismatch")
        mean = np.array(metadata["mean"], dtype="float64")
        std = np.array(metadata["std"], dtype="float64")
        if (
            mean.shape != (9,)
            or std.shape != (9,)
            or not np.isfinite(mean).all()
            or not np.isfinite(std).all()
            or (std <= 0).any()
        ):
            raise ValueError("Invalid normalization")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(
            str(ONNX_PATH), sess_options=options, providers=["CPUExecutionProvider"]
        )
        return session, mean, std
    except Exception as exc:
        raise HTTPException(
            503,
            "Land-cover estimates are not available on this server right now (the model files are missing or damaged). The other analyses still work.",
        ) from exc


def sand_is_not_built(labels: np.ndarray, refl: np.ndarray, bbox=None) -> np.ndarray:
    """Built-up pixels that the Optical built-up rule calls bare sand or soil become "other land".

    The model learnt from 2021 labels and still called open desert around Dubai built-up (69% vs the
    official 52%). The same sand/soil rule as the Optical built-up number (built_up_mask) moves those
    pixels back; on six checked boxes the mean gap to ESA WorldCover fell from 6.4 to 4.1 points.
    """
    from .optical_questions import built_up_mask

    if refl.shape[0] < 5 or labels.shape != refl.shape[1:]:
        return labels
    bands = dict(zip(("B02", "B03", "B04", "B08", "B11"), np.nan_to_num(refl[:5].astype("float32"))))
    pixel_m = 10.0
    if bbox is not None:
        west, south, east, north = bbox
        pixel_m = (east - west) * 111_320 * math.cos(math.radians((south + north) / 2)) / labels.shape[1]
    _, bare = built_up_mask(bands, pixel_m)
    out = labels.copy()
    out[(out == CLASSES.index("artificial_surface")) & bare] = CLASSES.index("other_land")
    return out


def analyze_multispectral(data, bbox=None, keep_labels=False):
    """Run the satellite model on a 7-band raster and summarise the result."""
    with MemoryFile(data) as memory, memory.open() as raster:
        if raster.count != 7:
            raise HTTPException(502, "Expected six reflectance bands and a clear-pixel mask.")
        refl = raster.read(list(range(1, 7)))
        clear = (raster.read(7) == 1) & np.isfinite(refl).all(axis=0)
    if not clear.any():
        raise HTTPException(422, "No clear valid pixels for satellite classification.")
    try:
        _, card = landcover_s2.load()
        labels = (
            landcover_s2.predict_for_bbox(refl, clear, bbox)
            if bbox is not None
            else landcover_s2.predict(refl, clear)
        )
    except Exception as exc:
        raise HTTPException(
            503,
            "Land-cover estimates are not available on this server right now (the model files are missing or damaged). The other analyses still work.",
        ) from exc
    labels = sand_is_not_built(labels, refl, bbox)
    counts = np.bincount(labels[clear], minlength=4)
    classes = [
        {
            "id": i,
            "label": name,
            "name": CLASS_TITLES[name],
            "fraction": round(float(counts[i] / clear.sum()), 4),
            "color": "#" + "".join(f"{v:02x}" for v in PALETTE[i]),
        }
        for i, name in enumerate(CLASSES)
    ]
    rgb = (np.minimum(1, np.maximum(0, refl[[2, 1, 0]] * 3) ** 0.85) * 255).astype("uint8")
    alpha = (clear.astype("uint8") * 255)[None]
    preview = png_data_uri(np.concatenate([rgb, alpha]))
    mask = png_data_uri(np.concatenate([PALETTE[labels].transpose(2, 0, 1), alpha]))
    digest = lambda uri: hashlib.sha256(base64.b64decode(uri.split(",", 1)[1])).hexdigest()
    extra = {"_labels": labels, "_clear": clear} if keep_labels else {}
    return {
        **extra,
        "answer": "Estimated land cover: "
        + ", ".join(f"{c['name']} {c['fraction']:.1%}" for c in classes)
        + ".",
        "model": "Gradient-boosted Sentinel-2 classifier · ESA WorldCover 2021 labels",
        "model_sha256": card["model_sha256"],
        "model_source": "backend/models/landcover_s2/model_card.json (training + held-out check: backend/eval/landcover)",
        "classes": classes,
        "valid_fraction": float(clear.mean()),
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "preview_png": preview,
        "preview_sha256": digest(preview),
        "mask_png": mask,
        "mask_sha256": digest(mask),
        "preprocessing": "B02,B03,B04,B08,B11,B12 reflectance clipped [0,1]; NDVI, NDWI, MNDWI, NDBI, BSI, SWIR ratio, brightness and their 3x3 / 9x9 neighbourhood mean and spread; SCL classes 4,5,6,7 only; 3x3 smoothing of class probabilities. Classified on the training pixel size (about 28 m, 512 px per 0.13°) and drawn back on the Full HD grid by smoothly upsampling the class probabilities.",
        "limitations": [
            "Estimate from one Sentinel-2 picture. It follows the official ESA WorldCover map, so it can repeat that map's mistakes.",
            "Details are about 28 m for a city box, so thin roads, single houses and small gardens mix with what is around them. Very dry fields and bare ground can still look like roofs.",
        ],
    }
