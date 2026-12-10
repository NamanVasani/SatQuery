# Model card: SatQuery flood-risk model (India sample regions, v1)

**Question it answers:** "Is this ~1 km cell likely to flood in a heavy monsoon, based on where floods were seen before?"
**Output:** a calibrated probability per cell, grouped as low (< 20%), medium (20–50%) and high (≥ 50%), plus SHAP reasons.

> Statistical susceptibility from past satellite-mapped floods (2000–2018). **Not a forecast** and **not for insurance, legal, property or evacuation decisions.**

## Data (all free, no account needed)

| Input | Source | Licence | How it is used |
|---|---|---|---|
| Labels: past flood extent | [Global Flood Database v1.4](https://global-flood-database.cloudtostreet.ai/) (Cloud to Street / DFO, MODIS 250 m, 913 events 2000–2018), bucket `gs://gfd_v1_4` | **CC BY-NC 4.0** | Max flooded share per cell over every event touching the region (Assam 65, Bihar 71, Kerala 24, Gujarat 73 events with flooding). Read as windows over HTTP, not downloaded whole. |
| Elevation, slope, 5 km relief | Copernicus DEM GLO-90 (AWS open data) | Copernicus DEM licence (free, attribution) | 98 tiles, ~580 MB |
| Height Above Nearest Drainage | ASF Global HAND 30 m (AWS `glo-30-hand`) | CC BY 4.0 | Read from the 8x overview (~240 m) |
| Rivers | HydroRIVERS v1.0 Asia (HydroSHEDS) | HydroSHEDS free licence (attribution) | Distance to rivers (≥100 km² upstream), to big rivers (≥300 m³/s), nearby river size |
| Monsoon rain | WorldClim 2.1 monthly precipitation, 5 arc-min, 1970–2000 | CC BY 4.0 | June–September total |
| Land cover | ESA WorldCover 2021 v200 | CC BY 4.0 | Shares of cropland, built-up, trees, wetland/mangrove (8x overview, 80 m) |

Not used (yet): soil (SoilGrids), IMD gridded rainfall, embankments/drainage. The Copernicus processing quota is not touched.
Checksums of every downloaded file and the list of flood events: [`data_manifest.json`](data_manifest.json).

**Licence warning:** the labels are CC BY-NC 4.0, so this model and the risk grid are derived from non-commercial data. Commercial use needs permission from Cloud to Street / DFO, or retraining on commercially usable labels (for example Sen1Floods11 or your own Sentinel-1 flood maps).

## Grid, label and cleaning

- Four sample regions: Assam (Brahmaputra valley), Bihar (Ganga and Kosi plains), Kerala (Western Ghats coast), Gujarat. Cells are 0.01° (about 1.1 km). 738,137 land cells.
- Label = 1 if at least 10% of the cell was flood water in at least one event (18.9% of cells overall: Assam 19.9%, Bihar 35.9%, Kerala 1.3%, Gujarat 12.6%).
- Cells that are mostly permanent water (JRC layer inside GFD, ≥ 50%) are removed, so the model is not rewarded for finding rivers.
- Latitude/longitude are **not** inputs, so the model cannot memorise places.

## Training and evaluation

- Model: LightGBM gradient boosting (300 trees, 31 leaves, min 200 cells per leaf), then isotonic calibration. Training used 4 threads at low priority.
- **Spatially blocked 5-fold cross-validation:** the map is cut into 0.5° blocks (~55 km, 352 blocks) and whole blocks go to one fold, so a test cell never has a near-identical neighbour in training. Calibration is cross-fitted (each fold calibrated on the other folds).
- Baselines: (1) the classic rule "flood-prone if HAND < t", with t picked on training folds (always 2 m); (2) logistic regression on the same features.

### Results (out-of-fold, all 738k cells)

| Model | ROC-AUC | PR-AUC | Recall at "high" | Precision at "high" | Brier |
|---|---|---|---|---|---|
| HAND < 2 m rule | 0.826 | 0.381 | 0.887* | 0.396* | – |
| Logistic regression | 0.936 | 0.760 | 0.633 | 0.688 | 0.079 |
| **LightGBM (calibrated)** | **0.967** | **0.872** | **0.773** | **0.789** | **0.057** |

\* The rule flags 42% of all land to get that recall. At "medium or high" (≥ 20%) LightGBM catches 93.7% of flooded cells while flagging 27% of land, with 65% precision.

Calibration is close to perfect out-of-fold: for example, cells predicted 0.5–0.6 flooded 55.6% of the time, and 0.9–1.0 flooded 96.1%.

### Per region (blocked CV)

| Region | ROC-AUC | PR-AUC | Recall high | Precision high | HAND rule AUC |
|---|---|---|---|---|---|
| Assam | 0.983 | 0.926 | 0.81 | 0.87 | 0.960 |
| Bihar | 0.902 | 0.836 | 0.75 | 0.74 | 0.831 |
| Kerala | 0.981 | 0.576 | 0.37 | 0.75 | 0.765 |
| Gujarat | 0.968 | 0.856 | 0.78 | 0.76 | 0.823 |

### Harder test: a region the model has never seen (train on 3, test on the 4th)

| Held-out region | ROC-AUC | PR-AUC | HAND rule AUC |
|---|---|---|---|
| Assam | 0.969 | 0.863 | 0.960 |
| Bihar | **0.752** | 0.582 | **0.831** |
| Kerala | 0.973 | 0.437 | 0.765 |
| Gujarat | 0.836 | 0.458 | 0.823 |

Honest reading: inside the four regions the model is strong. Moved to a **new** region it is much less reliable, and for Bihar it is worse than the simple HAND rule (Bihar's huge Kosi/Ganga floodplain floods far from "big rivers" compared with the other regions). Do not use this model outside the four regions without retraining.

### What drives it (mean |SHAP|, out-of-fold)

Slope, HAND, 5 km relief, distance to a big river, elevation, tree cover and monsoon rain, in that order. Land-cover shares matter little.

## How the app uses it

`backend/models/flood_risk/grid.npz` (1.7 MB) stores, per cell, the **out-of-fold** calibrated probability (each cell scored by a model that never saw its 55 km block) and per ~5 km block the mean SHAP values and inputs. The API (`/api/flood-risk/regions`, `/api/flood-risk/area`) only crops and summarises this grid. `model.json` (3.4 MB) is the final model trained on all cells with its calibration table; `predict.py` scores it with NumPy only (a test checks it matches LightGBM).

## Limits

- Labels are incomplete: MODIS misses floods under cloud, short floods and small/urban floods. "Low risk" can still flood (e.g. Kuttanad in Kerala shows low because few Kerala floods, including much of 2018, were captured cloud-free).
- 1 km cells; embankments, drains, dams and new construction are not modelled.
- Rain is a 1970–2000 climatology, not this year's rain or climate change.
- Only four regions; transfer to new regions is weaker (see above).
- Labels are CC BY-NC 4.0 (see licence warning).

## Reproduce

```bash
cd backend
python -m venv /tmp/flood-venv && /tmp/flood-venv/bin/pip install numpy==2.0.2 rasterio==1.4.3 lightgbm==4.7.0 scikit-learn==1.9.1 scipy pyshp
export FLOOD_DATA_DIR=/path/outside/git FLOOD_THREADS=4
/tmp/flood-venv/bin/python -m ml.flood_risk.download   # ~600 MB on disk
/tmp/flood-venv/bin/python -m ml.flood_risk.features   # reads GFD/HAND/WorldCover windows over HTTP
/tmp/flood-venv/bin/python -m ml.flood_risk.train      # writes backend/models/flood_risk/
```
Seed 42. On a shared laptop with a slow connection the whole run took about 2.5 hours, almost all of it network.
