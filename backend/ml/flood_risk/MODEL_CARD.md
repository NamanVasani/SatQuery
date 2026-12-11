# Model card: SatQuery flood-risk model (seven India sample regions, v2)

**Question it answers:** "Is this ~1 km cell likely to flood in a heavy monsoon, based on where floods were seen before?"
**Output:** a calibrated probability per cell, grouped as low (< 20%), medium (20–50%) and high (≥ 50%), plus SHAP reasons.

> Statistical susceptibility from past satellite-mapped floods (2000–2018). **Not a forecast** and **not for insurance, legal, property or evacuation decisions.**

## Data (all free, no account needed)

| Input | Source | Licence | How it is used |
|---|---|---|---|
| Labels: past flood extent | [Global Flood Database v1.4](https://global-flood-database.cloudtostreet.ai/) (Cloud to Street / DFO, MODIS 250 m, 913 events 2000–2018), bucket `gs://gfd_v1_4` | **CC BY-NC 4.0** | Max flooded share per cell over every event touching the region (Assam 65, Bihar 71, Kerala 24, Gujarat 73, eastern UP 57, West Bengal 71, Odisha 44 events with flooding). Read as windows over HTTP, not downloaded whole. |
| Elevation, slope, 5 km relief | Copernicus DEM GLO-90 (AWS open data) | Copernicus DEM licence (free, attribution) | 128 tiles (+ rivers and rain files: 130 files, ~730 MB) |
| Height Above Nearest Drainage | ASF Global HAND 30 m (AWS `glo-30-hand`) | CC BY 4.0 | Read from the 8x overview (~240 m) |
| Rivers | HydroRIVERS v1.0 Asia (HydroSHEDS) | HydroSHEDS free licence (attribution) | Distance to rivers (≥100 km² upstream), to big rivers (≥300 m³/s), nearby river size |
| Monsoon rain | WorldClim 2.1 monthly precipitation, 5 arc-min, 1970–2000 | CC BY 4.0 | June–September total |
| Land cover | ESA WorldCover 2021 v200 | CC BY 4.0 | Shares of cropland, built-up, trees, wetland/mangrove (8x overview, 80 m) |

Not used (yet): soil (SoilGrids), IMD gridded rainfall, embankments/drainage. The Copernicus processing quota is not touched.
Checksums of every downloaded file and the list of flood events: [`data_manifest.json`](data_manifest.json).

**Licence warning:** the labels are CC BY-NC 4.0, so this model and the risk grid are derived from non-commercial data. Commercial use needs permission from Cloud to Street / DFO, or retraining on commercially usable labels (for example Sen1Floods11 or your own Sentinel-1 flood maps).

## Grid, label and cleaning

- Seven sample regions: Assam (Brahmaputra valley), Bihar (Ganga and Kosi plains), Kerala (Western Ghats coast), Gujarat, and since v2 eastern Uttar Pradesh (Ghaghara and Rapti plains), West Bengal (lower Ganga plain and delta) and Odisha (Mahanadi delta and coast). The three new boxes do not overlap the first four. Cells are 0.01° (about 1.1 km). 957,969 land cells.
- Label = 1 if at least 10% of the cell was flood water in at least one event (19.6% of cells overall).
- Cells that are mostly permanent water (JRC layer inside GFD, ≥ 50%) are removed, so the model is not rewarded for finding rivers.
- Latitude/longitude are **not** inputs, so the model cannot memorise places.

## Inputs (17)

The 13 v1 inputs (elevation, slope, 5 km relief, HAND mean and low share, river distances and size, monsoon rain, four land-cover shares) plus, new in v2, **broad relief**: height above the lowest ground and height compared with the average ground within about 27 km and 55 km. They are computed from the same elevation grid (no new download). Big floodplains like Bihar's flood far from big rivers, but they are the lowest ground for tens of kilometres; v1 could not see that.

## Training and evaluation

- Model: LightGBM gradient boosting (300 trees, 31 leaves, min 200 cells per leaf), then isotonic calibration.
- **Spatially blocked 5-fold cross-validation:** 0.5° blocks (~55 km, 451 blocks); whole blocks go to one fold. Calibration is cross-fitted.
- Baselines: (1) the rule "flood-prone if HAND < t" (t picked on training folds); (2) logistic regression on the same inputs.

### Results (out-of-fold, all cells, seven regions)

| Model | ROC-AUC | PR-AUC | Recall at "high" | Precision at "high" | Brier |
|---|---|---|---|---|---|
| HAND rule | 0.804 | 0.372 | 0.864* | 0.368* | – |
| Logistic regression | 0.917 | 0.722 | 0.565 | 0.692 | 0.090 |
| **LightGBM v2 (calibrated)** | **0.962** | **0.868** | **0.736** | **0.812** | **0.061** |

\* The rule flags 46% of all land to get that recall.

### Per region (blocked CV)

| Region | ROC-AUC | PR-AUC | Recall high | Precision high | HAND rule AUC |
|---|---|---|---|---|---|
| Assam | 0.986 | 0.942 | 0.81 | 0.90 | 0.960 |
| Bihar | 0.922 | 0.869 | 0.76 | 0.79 | 0.831 |
| Kerala | 0.978 | 0.504 | 0.35 | 0.70 | 0.765 |
| Gujarat | 0.971 | 0.874 | 0.79 | 0.81 | 0.823 |
| Eastern UP | 0.865 | 0.680 | 0.46 | 0.76 | 0.713 |
| West Bengal | 0.907 | 0.814 | 0.71 | 0.75 | 0.736 |
| Odisha | 0.953 | 0.824 | 0.74 | 0.75 | 0.769 |

### Harder test: a region the model has never seen (the reason for v2)

`compare_regions.py` holds out one whole region at a time. **v1** = v1 inputs trained on the first four regions only (minus the held-out one); **v2** = v2 inputs trained on all six other regions.

| Held-out region | v1 ROC-AUC | v2 ROC-AUC | v1 PR-AUC | v2 PR-AUC | HAND rule AUC |
|---|---|---|---|---|---|
| Assam | 0.969 | **0.978** | 0.863 | 0.902 | 0.960 |
| Bihar | 0.752 | **0.876** | 0.582 | 0.784 | 0.831 |
| Kerala | 0.973 | **0.968** | 0.437 | 0.387 | 0.765 |
| Gujarat | 0.836 | **0.856** | 0.458 | 0.486 | 0.823 |
| Eastern UP | 0.772 | **0.786** | 0.530 | 0.571 | 0.713 |
| West Bengal | 0.843 | **0.898** | 0.671 | 0.805 | 0.736 |
| Odisha | 0.933 | **0.951** | 0.696 | 0.818 | 0.769 |

Decision rule (fixed before the run): keep v2 only if it beats v1 on average over the first four held-out regions, beats the HAND rule on Bihar, and is never more than 0.01 AUC worse than v1. Result: **kept** (mean AUC over the first four 0.882 → 0.919; Bihar 0.752 → 0.876, rule 0.831). v2 now beats the HAND rule on every held-out region.

Honest notes: (1) four v2 variants were compared on these held-out regions (more regions only: Bihar 0.812, still below the rule; + monotone constraints: 0.816; + broad relief: 0.876; both: 0.864); the simplest of the two best was kept, so the held-out numbers are slightly optimistic. (2) Kerala's PR-AUC fell (0.437 → 0.387; ROC-AUC 0.973 → 0.968, inside the 0.01 limit): very few Kerala cells are labelled flooded (1.3%). (3) Eastern UP is the hardest new region (0.786).

### What drives it (mean |SHAP|, out-of-fold)

slope_deg, hand_mean_m, relief_27km_m, relief_5km_m, elevation_m, big_river_distance_km, tree_share, relief_55km_m, in that order.

## How the app uses it

`backend/models/flood_risk/grid.npz` (1.7 MB) stores, per cell, the **out-of-fold** calibrated probability (each cell scored by a model that never saw its 55 km block) and per ~5 km block the mean SHAP values and inputs. The API (`/api/flood-risk/regions`, `/api/flood-risk/area`) only crops and summarises this grid. `model.json` (3.4 MB) is the final model trained on all cells with its calibration table; `predict.py` scores it with NumPy only (a test checks it matches LightGBM).

## Limits

- Labels are incomplete: MODIS misses floods under cloud, short floods and small/urban floods. "Low risk" can still flood (e.g. Kuttanad in Kerala shows low because few Kerala floods, including much of 2018, were captured cloud-free).
- 1 km cells; embankments, drains, dams and new construction are not modelled.
- Rain is a 1970–2000 climatology, not this year's rain or climate change.
- Only seven regions; transfer to new regions is weaker than inside them (see above).
- Labels are CC BY-NC 4.0 (see licence warning).

## Reproduce

```bash
cd backend
python -m venv /tmp/flood-venv && /tmp/flood-venv/bin/pip install numpy==2.0.2 rasterio==1.4.3 lightgbm==4.7.0 scikit-learn==1.9.1 scipy pyshp
export FLOOD_DATA_DIR=/path/outside/git FLOOD_THREADS=4 FLOOD_NET_THREADS=1  # one download at a time
/tmp/flood-venv/bin/python -m ml.flood_risk.download   # ~600 MB on disk
/tmp/flood-venv/bin/python -m ml.flood_risk.features   # reads GFD/HAND/WorldCover windows over HTTP
/tmp/flood-venv/bin/python -m ml.flood_risk.compare_regions  # held-out region test (v1 vs v2 vs rule)
/tmp/flood-venv/bin/python -m ml.flood_risk.train      # writes backend/models/flood_risk/
```
Seed 42. On a shared laptop with a slow connection the whole run took about 2.5 hours, almost all of it network.
