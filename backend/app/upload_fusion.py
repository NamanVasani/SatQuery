"""Co-registered uploaded reflectance/backscatter evidence, never inferred sensor calibration."""

import base64
import hashlib
from datetime import datetime
from typing import Literal
from pathlib import Path

import numpy as np
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from rasterio.enums import ColorInterp, Resampling
from rasterio import Env
from rasterio.io import MemoryFile
from affine import Affine

from .landcover import png_data_uri

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class FusionUploadSpec(BaseModel):
    """Band choices and timestamps for an optical + radar upload."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)
    green_band: int = Field(ge=1, le=32)
    nir_band: int = Field(ge=1, le=32)
    sar_band: int = Field(ge=1, le=32)
    optical_units: Literal["reflectance_0_1"]
    sar_units: Literal["db", "linear_power"]
    polarization: Literal["VV", "VH", "HH", "HV"]
    backscatter_quantity: Literal["sigma0", "gamma0"]
    optical_sensor: str = Field(min_length=2, max_length=80)
    sar_sensor: str = Field(min_length=2, max_length=80)
    optical_acquired_at: datetime
    sar_acquired_at: datetime
    calibration_reference: str = Field(min_length=8, max_length=500)
    ndwi_threshold: float = Field(default=0.2, ge=-1, le=1)
    sar_threshold_db: float = Field(default=-17, ge=-80, le=20)

    @field_validator("optical_acquired_at", "sar_acquired_at")
    @classmethod
    def timezone_required(cls, value):
        """Require timestamps with a timezone."""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Acquisition timestamps require an explicit timezone.")
        return value


def read_band(dataset, band, shape):
    """Read one measurement band from a raster, rejecting missing or alpha bands."""
    if band > dataset.count or dataset.colorinterp[band - 1] == ColorInterp.alpha:
        raise HTTPException(422, "A selected measurement band is missing or is an alpha channel.")
    if np.dtype(dataset.dtypes[band - 1]).kind == "c":
        raise HTTPException(
            422,
            "Complex SAR/SLC or optical samples are unsupported. Supply calibrated real-valued reflectance/backscatter; do not discard the imaginary component.",
        )
    if (
        max(h * w for h, w in dataset.block_shapes)
        * dataset.count
        * max(np.dtype(dtype).itemsize for dtype in dataset.dtypes)
        > 64 * 1024 * 1024
    ):
        raise HTTPException(422, "Raster blocks exceed the safe decompression limit. Retile the source.")
    values = dataset.read(band, out_shape=shape, resampling=Resampling.nearest).astype("float32")
    valid = dataset.read_masks(band, out_shape=shape, resampling=Resampling.nearest) > 0
    for index, interpretation in enumerate(dataset.colorinterp, 1):
        if interpretation == ColorInterp.alpha:
            valid &= dataset.read(index, out_shape=shape, resampling=Resampling.nearest) > 0
    return values, valid & np.isfinite(values)


def analyze_uploaded_fusion(optical_data, sar_data, spec: FusionUploadSpec):
    """Fuse uploaded optical and radar rasters into joint water statistics."""
    if spec.green_band == spec.nir_band:
        raise HTTPException(422, "Green and NIR must be different calibrated optical bands.")
    with (
        Env(GDAL_CACHEMAX=64 * 1024 * 1024),
        MemoryFile(optical_data) as om,
        om.open() as optical,
        MemoryFile(sar_data) as sm,
        sm.open() as sar,
    ):
        if (
            not optical.crs
            or optical.transform.is_identity
            or optical.crs != sar.crs
            or optical.transform != sar.transform
            or optical.shape != sar.shape
        ):
            raise HTTPException(
                422,
                "Both sources require an identical CRS, transform, dimensions and bounds. Co-register them before uploading.",
            )
        factor = min(1, 512 / max(optical.width, optical.height))
        shape = (max(1, round(optical.height * factor)), max(1, round(optical.width * factor)))
        green, gm = read_band(optical, spec.green_band, shape)
        nir, nm = read_band(optical, spec.nir_band, shape)
        radar, rm = read_band(sar, spec.sar_band, shape)
        original_grid = {
            "crs": str(optical.crs),
            "transform": list(optical.transform),
            "width": optical.width,
            "height": optical.height,
        }
        transform = optical.transform * Affine.scale(optical.width / shape[1], optical.height / shape[0])
    for values, mask in ((green, gm), (nir, nm)):
        if np.any((values[mask] < 0) | (values[mask] > 1)):
            raise HTTPException(
                422,
                "Optical inputs must already be calibrated reflectance in [0,1]. Raw DN/radiance is unsupported; apply verified provider calibration first.",
            )
    if spec.sar_units == "linear_power":
        if np.any(radar[rm] < 0):
            raise HTTPException(
                422,
                "Linear calibrated power cannot be negative. Amplitude and raw DN inputs are unsupported.",
            )
        rm &= radar > 0
        radar = 10 * np.log10(np.where(rm, radar, 1))
    if np.any((radar[rm] < -100) | (radar[rm] > 50)):
        raise HTTPException(
            422,
            "Backscatter values fall outside the supported [-100,50] dB range. Verify calibration and declared units.",
        )
    green = np.where(gm, green, 0)
    nir = np.where(nm, nir, 0)
    radar = np.where(rm, radar, 0)
    denominator = green + nir
    valid = gm & nm & rm & (denominator > 1e-8)
    if not valid.any():
        raise HTTPException(422, "The selected bands have no common valid calibrated pixels.")
    ndwi = np.divide(green - nir, denominator, out=np.zeros_like(green), where=denominator > 1e-8)
    optical_signal = ndwi > spec.ndwi_threshold
    radar_signal = radar < spec.sar_threshold_db
    joint = optical_signal & radar_signal
    statistics = {
        "joint_valid_pixels": int(valid.sum()),
        "joint_valid_fraction": float(valid.mean()),
        "optical_water_sensitive_fraction": float(optical_signal[valid].mean()),
        "low_backscatter_fraction": float(radar_signal[valid].mean()),
        "joint_signal_fraction": float(joint[valid].mean()),
        "signal_agreement_fraction": float((optical_signal[valid] == radar_signal[valid]).mean()),
        "mean_ndwi": float(ndwi[valid].mean()),
        "mean_backscatter_db": float(radar[valid].mean()),
    }
    alpha = (valid.astype("uint8") * 255)[None]
    optical_rgb = np.stack(
        [np.clip(-ndwi, 0, 1) * 255, np.clip(ndwi, 0, 1) * 200, np.clip(ndwi, 0, 1) * 255]
    ).astype("uint8")
    gray = (np.clip((radar + 30) / 35, 0, 1) * 255).astype("uint8")
    radar_rgb = np.repeat(gray[None], 3, axis=0)
    joint_rgb = np.zeros((3, *shape), dtype="uint8")
    joint_rgb[1:, joint] = 255
    image = lambda values: png_data_uri(np.concatenate([values, alpha]))
    signal = np.where(valid, joint.astype("uint8"), 255).astype("uint8")
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff",
            width=shape[1],
            height=shape[0],
            count=1,
            dtype="uint8",
            crs=original_grid["crs"],
            transform=transform,
            nodata=255,
        ) as target:
            target.write(signal, 1)
            target.set_band_description(
                1, "Experimental joint NDWI/low-backscatter threshold signal, not validated water labels"
            )
        signal_tiff = "data:image/tiff;base64," + base64.b64encode(memory.read()).decode()
    gap = abs((spec.optical_acquired_at - spec.sar_acquired_at).total_seconds()) / 3600
    sources = {
        "optical_sha256": hashlib.sha256(optical_data).hexdigest(),
        "sar_sha256": hashlib.sha256(sar_data).hexdigest(),
    }
    return {
        "question_interpretation": "Compare calibrated optical water-sensitive and low radar-backscatter evidence on their common sampled grid.",
        "answer": f"Joint optical and {spec.polarization} low-backscatter signals cover {statistics['joint_signal_fraction']:.1%} of common valid sampled pixels. This is threshold evidence, not a validated water/flood classification.",
        "statistics": statistics,
        "sources": sources,
        "declared_metadata": spec.model_dump(mode="json"),
        "method_sha256": IMPLEMENTATION_SHA256,
        "input_grid": original_grid,
        "derived_grid": {
            "crs": original_grid["crs"],
            "transform": list(transform),
            "width": shape[1],
            "height": shape[0],
        },
        "acquisition_gap_hours": gap,
        "optical_png": image(optical_rgb),
        "sar_png": image(radar_rgb),
        "joint_png": image(joint_rgb),
        "joint_signal_tiff": signal_tiff,
        "joint_signal_tiff_sha256": hashlib.sha256(
            base64.b64decode(signal_tiff.split(",", 1)[1])
        ).hexdigest(),
        "confidence_kind": "No calibrated semantic confidence. Valid fraction measures data coverage, not accuracy.",
        "execution_trace": [
            {
                "tool": "validate_declared_grid_and_bands",
                "status": "passed",
                "parameters": {"green": spec.green_band, "nir": spec.nir_band, "sar": spec.sar_band},
            },
            {
                "tool": "normalize_declared_backscatter_units",
                "status": "passed",
                "parameters": {
                    "input_units": spec.sar_units,
                    "quantity": spec.backscatter_quantity,
                    "polarization": spec.polarization,
                },
            },
            {
                "tool": "joint_threshold_evidence",
                "status": "passed",
                "parameters": {
                    "ndwi_above": spec.ndwi_threshold,
                    "backscatter_below_db": spec.sar_threshold_db,
                },
            },
        ],
        "limitations": [
            "Sensor names, dates, band identities and calibration reference are user-declared; value/grid checks do not independently authenticate these claims.",
            "Only already-calibrated optical reflectance [0,1] and calibrated sigma0/gamma0 SAR power or dB are supported. Raw DN/amplitude and automatic sensor calibration are unsupported.",
            "Statistics and exported signal use a nearest-neighbour common grid with longest edge at most 512 pixels (pictures are enlarged to 1920 px for display); they are sampled estimates, not full-raster/native-resolution measurements or area estimates.",
            "NDWI and low SAR backscatter are imperfect water-sensitive proxies; polarization, incidence angle, speckle, shadows and calibration affect them. No semantic fusion model or private Cartosat/RISAT accuracy is claimed.",
            "Maps show the source pixel-grid proportions; ground scale varies with CRS and pixel geometry. Identical grids do not prove subpixel image registration.",
            f"User-declared acquisition gap: {gap:.2f} hours. Observations are not necessarily simultaneous; seasonal/temporal changes can affect agreement.",
            "NDWI map: negative red, positive cyan; radar display clips [-30,5] dB only for visualization; joint cyan marks both thresholds. Transparent pixels have no common valid measurement.",
        ],
    }
