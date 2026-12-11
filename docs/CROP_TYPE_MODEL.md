# Crop-type model card

**SatQuery crop-type classifier (rabi season, India)**, version 1.0.0. LightGBM multiclass (lgb_balanced), 300 rounds.
Model file `backend/models/crop_type/model.txt`, SHA-256 `449d0ce6427c734e7717bcb23c90d898a558aa479de98ee57a121e425b59fea5` (checked at load).

## What it does

Given a point in India and a rabi (winter) season, it reads every usable Sentinel-2 image of that
20 m pixel from 1 November to 30 April, builds NDVI, EVI2 and NDMI curves plus phenology
(green-up, peak, dry-down dates) and predicts one of: Wheat, Mustard, Sugarcane, Rice, Maize, Other crop (lentil, gram, pea, potato, garlic, coriander, berseem), No crop / fallow.

Intended use: Teaching / exploration: rough crop type of a field in the rabi season in north and east India.

Not for: Insurance, subsidy, legal or any per-farmer decision. Kharif crops, cotton, other states and other years are unvalidated.

## Data and licences

- Labels: AgriFieldNet Competition Dataset v1.0 (Radiant Earth Foundation & IDinsight, 2022), train split, field-level ground survey labels. Licence **CC-BY-4.0**, DOI https://doi.org/10.34911/rdnt.wu92p1.
- Label season: Rabi 2021-22 (dataset chip imagery matched to Sentinel-2 of 20 March 2022, r=0.996).
- Imagery: Sentinel-2 L2A COGs from AWS Open Data (sentinel-cogs) via Element84 Earth Search STAC; Copernicus Sentinel data terms (free, attribution). No Copernicus processing quota is used.
- States: Uttar Pradesh, Bihar, Odisha, Rajasthan. Sampling: the 16 most field-dense 20 km x 20 km map blocks (of 100 with labels), to keep downloads small on a slow link.
- Fields: 2391 used, 2 dropped (fewer than 4 clear dates).
- Class counts: wheat 1107, mustard 374, sugarcane 73, rice 33, maize 100, other_crop 139, fallow 565.
- **Cotton is not available** in any free Indian ground-label set we could use, so the model has no cotton class.
  Other free sources checked: ESA WorldCereal (CC-BY-4.0, but these are model-made maps with maize/cereal
  classes only, not ground truth), SICKLE (Tamil Nadu paddy, access by request, non-commercial).

## How it was tested (no leakage)

spatially blocked: 20 km map blocks; 20% of blocks held out as the final test set; 5-fold GroupKFold over the rest for model selection. Train 1812 fields, test 579 fields in 4 blocks the model never saw.

## Results on the held-out test blocks

| Model | Overall accuracy | Macro F1 |
|---|---|---|
| always 'wheat' | 44.7% | 0.088 |
| nearest typical NDVI curve (no ML) | 34.4% | 0.183 |
| random forest on 7 simple band/NDVI stats | 40.9% | 0.225 |
| LightGBM multiclass (lgb_balanced), 300 rounds | 50.1% | 0.238 |

Per class (final model):

| Class | Precision | Recall | F1 | Test fields |
|---|---|---|---|---|
| wheat | 61.6% | 84.2% | 0.71 | 259 |
| mustard | 36.7% | 42.3% | 0.39 | 104 |
| sugarcane | 46.7% | 25.9% | 0.33 | 27 |
| rice | 0.0% | 0.0% | 0.00 | 0 |
| maize | 0.0% | 0.0% | 0.00 | 6 |
| other_crop | 6.7% | 1.9% | 0.03 | 53 |
| fallow | 28.6% | 15.4% | 0.20 | 130 |

Confusion matrix (rows = true, columns = predicted):

| true \ pred | wheat | mustard | sugarcane | rice | maize | other_crop | fallow |
|---|---|---|---|---|---|---|---|
| wheat | 218 | 23 | 0 | 0 | 2 | 5 | 11 |
| mustard | 33 | 44 | 4 | 0 | 1 | 3 | 19 |
| sugarcane | 5 | 2 | 7 | 0 | 0 | 0 | 13 |
| rice | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| maize | 5 | 1 | 0 | 0 | 0 | 0 | 0 |
| other_crop | 28 | 15 | 0 | 0 | 2 | 1 | 7 |
| fallow | 65 | 35 | 4 | 0 | 0 | 6 | 20 |

Per region (approximate state from coordinates):

| Region | Fields | Accuracy | Macro F1 | RF baseline accuracy |
|---|---|---|---|---|
| Uttar Pradesh (approx.) | 579 | 50.1% | 0.238 | 40.9% |

Is the confidence meaningful? Accuracy of test fields grouped by the model's top probability:

| Confidence | Fields | Accuracy |
|---|---|---|
| 0.0-0.4 | 22 | 22.7% |
| 0.4-0.6 | 148 | 31.8% |
| 0.6-0.8 | 159 | 39.0% |
| 0.8-1.0 | 250 | 70.4% |

5-fold blocked cross-validation on the training part (used only to choose the model):

- curve_rule: accuracy 37.5%, macro F1 0.237
- rf_simple: accuracy 51.7%, macro F1 0.289
- lgb_plain: accuracy 63.5%, macro F1 0.301
- lgb_balanced: accuracy 63.7%, macro F1 0.319

Most useful features (LightGBM gain): ndmi_d150, ndvi_d120, evi2_d150, ndvi_d010, ndvi_d000, evi2_d000, evi2_d160, ndmi_max, ndmi_d140, evi2_d130.

## Limits

- Trained on AgriFieldNet (CC-BY-4.0) ground labels from the 2021-22 rabi (winter) season in Uttar Pradesh, Bihar, Odisha and Rajasthan. Other states, years and the kharif (monsoon) season are outside the training data.
- Cotton is not in any free Indian label set we could use, so the model cannot say 'cotton'. Kharif crops (rice, cotton, most maize) are judged only from their rabi-season signal.
- Prediction uses one 20 m x 20 m Sentinel-2 pixel at the point you pick. Fields smaller than that, mixed fields and field edges are often wrong.
- Cloudy seasons leave gaps in the curve; with fewer than 4 clear dates no prediction is made.
- Probabilities are the model's scores, not calibrated certainty. Check the measured accuracy per class on this page before trusting a label.
- Small test set for minority classes (see 'Test fields'): their scores have wide uncertainty.
