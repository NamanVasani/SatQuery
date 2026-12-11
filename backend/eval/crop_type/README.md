# Crop-type model: how it was built

Run from `backend/` with a venv that has `requirements.txt` plus `scikit-learn pandas`.
Data goes in a scratch folder outside Git.

1. Download AgriFieldNet train labels (CC-BY-4.0) from
   `https://radiantearth.blob.core.windows.net/mlhub/ref_agrifieldnet_competition_v1/train_labels/`.
2. `python eval/crop_type/build_fields.py <labels_dir> fields.csv` - one row per field (majority label, centroid).
3. `python eval/crop_type/find_label_date.py <chip_B04.tif> <date range>` - matched the dataset's own chip image
   to Sentinel-2 of 2022-03-20 (r = 0.996), so labels are rabi 2021-22 (season year 2022).
4. `SATQ_BACKEND=$PWD python eval/crop_type/fetch_series.py fields.csv 2022 series/ 16` - reads the season's
   Sentinel-2 values from AWS Open Data COGs found via Earth Search (no Copernicus quota). Resumable.
5. `SATQ_BACKEND=$PWD python eval/crop_type/train.py series/ models/crop_type/` - blocked split, baselines,
   LightGBM, writes `model.txt` and `model_card.json` (with SHA-256).

Feature code lives in `app/crop_type.py` and is shared by training and the API.
See `docs/CROP_TYPE_MODEL.md` for the model card.
