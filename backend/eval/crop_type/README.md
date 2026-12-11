# Crop-type model: how it was built

Run from `backend/` with a venv that has `requirements.txt` plus `pandas`.
Data goes in a scratch folder outside Git.

1. Download AgriFieldNet train labels (CC-BY-4.0) from
   `https://radiantearth.blob.core.windows.net/mlhub/ref_agrifieldnet_competition_v1/train_labels/`.
2. `python eval/crop_type/build_fields.py <labels_dir> fields.csv` - one row per field (majority label, centroid).
3. `python eval/crop_type/find_label_date.py <chip_B04.tif> <date range>` - matched the dataset's own chip image
   to Sentinel-2 of 2022-03-20 (r = 0.996), so labels are rabi 2021-22 (season year 2022).
4. `SATQ_BACKEND=$PWD python eval/crop_type/fetch_series.py fields.csv 2022 series/ 16` - reads the season's
   Sentinel-2 values from AWS Open Data COGs found via Earth Search (no Copernicus quota). Resumable.
5. (v1, kept for history) `SATQ_BACKEND=$PWD python eval/crop_type/train.py series/ out_v1/`.

## v2 (current model, 4534 fields in 46 blocks)

Fetching is throttled on purpose so the live app keeps its bandwidth: `SATQ_FETCH_WORKERS` (default 1)
and `SATQ_FETCH_PAUSE` seconds (default 1.0). The 30 extra blocks took about 1 hour.

6. Make `fields_rest.csv` = rows of `fields.csv` whose `field_id` is not in `series/fields_used.csv`.
7. `SATQ_BACKEND=$PWD python eval/crop_type/fetch_series.py fields_rest.csv 2022 series_more/ 30`
8. `SATQ_BACKEND=$PWD python eval/crop_type/train_v2.py series/ series_more/ out_v2/` - one shared held-out set
   (v1's 4 test blocks + 20% of the new blocks), block-grouped CV picks the model (LightGBM variants vs
   balanced random forest), scores majority / v1 / v2 on the same fields, block bootstrap of the gain.
   Writes the model + `model_card.json` only if v2 is clearly better (else exit code 3, keep v1).
   Uses at most 4 CPU threads; takes a few minutes.
9. Copy `out_v2/model.joblib` and `out_v2/model_card.json` to `models/crop_type/`, then
   `python eval/crop_type/write_model_card.py` regenerates `docs/CROP_TYPE_MODEL.md`.

Feature code lives in `app/crop_type.py` and is shared by training and the API.
See `docs/CROP_TYPE_MODEL.md` for the model card.
