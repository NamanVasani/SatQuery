"""Frozen four-class Sentinel-2 U-Net; RGB uploads keep their aerial model."""

import base64
import hashlib
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import HTTPException
from rasterio.io import MemoryFile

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


def analyze_multispectral(data):
    """Run the satellite model on a 7-band raster and summarise the result."""
    with MemoryFile(data) as memory, memory.open() as raster:
        if raster.count != 7:
            raise HTTPException(502, "Expected six reflectance bands and a clear-pixel mask.")
        refl = raster.read(list(range(1, 7)))
        clear = (raster.read(7) == 1) & np.isfinite(refl).all(axis=0)
    if not clear.any():
        raise HTTPException(422, "No clear valid pixels for satellite classification.")
    session, mean, std = onnx_model()
    logits = session.run(None, {"input": features(refl, clear, mean, std)[None]})[0]
    if logits.shape != (1, 4, *clear.shape) or not np.isfinite(logits).all():
        raise HTTPException(502, "Invalid satellite model predictions.")
    labels = logits[0].argmax(0)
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
    return {
        "answer": "Model-estimated land cover: "
        + ", ".join(f"{c['name']} {c['fraction']:.1%}" for c in classes)
        + ".",
        "model": "Compact multispectral U-Net · Dynamic World",
        "model_sha256": SHA256,
        "model_source": "Local frozen experiment: backend/validation/dynamicworld-final-amended-20261114/protocol.json",
        "classes": classes,
        "valid_fraction": float(clear.mean()),
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "preview_png": preview,
        "preview_sha256": digest(preview),
        "mask_png": mask,
        "mask_sha256": digest(mask),
        "preprocessing": "B02,B03,B04,B08,B11,B12 reflectance clipped [0,1]; NDVI,NDWI,NDBI; frozen train mean/std; masked tenth channel. SCL classes 4,5,6,7 only.",
        "limitations": [
            "Experimental four-class model; 48-scene frozen holdout: 74.36% pixel accuracy, 58.04% mean IoU. Artificial-surface IoU 31%; no object counts.",
            "Live mosaics, resampling, cloud and domain differences can affect accuracy; holdout metrics are not per-image confidence.",
        ],
    }
