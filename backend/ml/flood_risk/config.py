"""Shared settings for the flood-risk training pipeline.

Every data source here is free and downloadable without an account.
Heavy data goes to FLOOD_DATA_DIR (default: ./flood-data, outside Git).
"""

import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("FLOOD_DATA_DIR", "flood-data")).resolve()
RAW_DIR = DATA_DIR / "raw"
FEATURE_DIR = DATA_DIR / "features"
REPO_MODEL_DIR = Path(__file__).resolve().parents[2] / "models" / "flood_risk"

# Grid cell size in degrees (0.01 deg is about 1.1 km in India).
CELL_DEG = 0.01

# Sample regions (west, south, east, north). Chosen to cover four very different
# flood types: Brahmaputra valley, Ganga plain, monsoon coast/hills, arid/coastal west.
REGIONS = {
    "assam": {"name": "Assam (Brahmaputra valley)", "bbox": (89.70, 24.10, 96.00, 28.00)},
    "bihar": {"name": "Bihar (Ganga and Kosi plains)", "bbox": (83.30, 24.30, 88.30, 27.60)},
    "kerala": {"name": "Kerala (Western Ghats coast)", "bbox": (74.80, 8.20, 77.50, 12.80)},
    "gujarat": {"name": "Gujarat (Saurashtra, Kutch, mainland)", "bbox": (68.10, 20.10, 74.50, 24.70)},
    # v2: three more plains/delta regions that do not overlap the first four, so Bihar-like
    # floodplains (Ghaghara/Rapti, lower Ganga, Mahanadi delta) are seen in training.
    "east_up": {"name": "Eastern Uttar Pradesh (Ghaghara and Rapti plains)", "bbox": (80.00, 25.00, 83.30, 28.40)},
    "west_bengal": {"name": "West Bengal (lower Ganga plain and delta)", "bbox": (86.80, 21.50, 89.00, 24.30)},
    "odisha": {"name": "Odisha (Mahanadi delta and coast)", "bbox": (84.50, 19.50, 87.00, 21.50)},
}
FIRST_REGIONS = ("assam", "bihar", "kerala", "gujarat")

# Parallel network reads/downloads (keep 1 on a shared connection).
NET_THREADS = int(os.environ.get("FLOOD_NET_THREADS", "4"))

# Spatial blocks for cross-validation (0.5 deg ~ 55 km): whole blocks go to one fold,
# so neighbouring, near-identical cells are never split between train and test.
BLOCK_DEG = 0.5
N_FOLDS = 5
SEED = 42

# A cell counts as "flooded" when at least this share of it was flood water in at
# least one Global Flood Database event (permanent water is removed first).
FLOOD_FRACTION_LABEL = 0.10
# Cells that are mostly permanent water (rivers, lakes, sea) are left out.
PERMANENT_WATER_MAX = 0.50

# Risk classes shown in the app, on the calibrated probability.
RISK_MEDIUM = 0.20
RISK_HIGH = 0.50

SOURCES = {
    "gfd": "https://storage.googleapis.com/gfd_v1_4/",
    "dem": "https://copernicus-dem-90m.s3.amazonaws.com/",
    "hand": "https://glo-30-hand.s3.amazonaws.com/v1/2021/",
    "worldcover": "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/",
    "rivers": "https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_as_shp.zip",
    "rain": "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_5m_prec.zip",
}
