# Crop-type model card

**SatQuery crop-type classifier (rabi season, India)**, version 2.0.0. Random forest (random_forest_balanced), 400 trees.
Model file `backend/models/crop_type/model.joblib`, SHA-256 `25e66ee65d77c99913044046e4465278e718c549e7d29d41948b773f4beab614` (checked at load).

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
- States: Uttar Pradesh and Bihar (approx., from coordinates). Sampling: the 46 most field-dense 20 km x 20 km map blocks of AgriFieldNet (v1 used 16).
- Fields: 4534 used, 4 dropped (fewer than 4 clear dates).
- Class counts: wheat 1718, mustard 783, sugarcane 153, rice 88, maize 241, other_crop 234, fallow 1317.
- **Cotton is not available** in any free Indian ground-label set we could use, so the model has no cotton class.
  Other free sources checked: ESA WorldCereal (CC-BY-4.0, but these are model-made maps with maize/cereal
  classes only, not ground truth), SICKLE (Tamil Nadu paddy, access by request, non-commercial).
- **No free kharif (monsoon) ground labels for India were found** (checked Dec 2026): AgriFieldNet is rabi-only;
  CropHarvest (CC BY-SA 4.0) has no Indian crop-type labels; Plantix-based kharif labels (Wang et al. 2020,
  Andhra Pradesh/Telangana rice and cotton) are not openly released; EuroCrops and LUCAS are Europe-only.
  So rice, cotton and kharif maize cannot be trained or measured honestly.
- Sentinel-1 radar (would help rice) was tried but not used: reading it needs tens of MB per map block,
  which the project's home connection cannot do without slowing the live app.

## How it was tested (no leakage)

spatially blocked by 20 km map block. Test = v1's own 4 held-out blocks + 20% of the new blocks (v1 never saw any of them). Model chosen by 5-fold GroupKFold on the training blocks only.. Train 3519 fields, test 1015 fields in 10 blocks the model never saw.

## Results on the held-out test blocks

| Model | Overall accuracy | Macro F1 |
|---|---|---|
| always 'wheat' | 41.5% | 0.084 |
| v1.0.0 model (rabi, 16 blocks) | 51.5% | 0.271 |
| **v2.0.0**: Random forest (random_forest_balanced), 400 trees | 57.2% | 0.414 |

v2 minus v1, 95% interval from 2000 resamples of whole test blocks: macro F1 +0.030 to +0.199; accuracy -2.4 to +16.3 points. Macro F1 gain is clear; the accuracy gain is likely but its interval touches zero.

Per class (final model; previous model's F1 on the same fields for comparison).
Classes with fewer than 10 test fields are **not tested**: their numbers mean nothing.

| Class | Precision | Recall | F1 | Previous model F1 | Test fields |
|---|---|---|---|---|---|
| wheat | 67.2% | 74.6% | 0.71 | 0.68 | 421 |
| mustard | 50.3% | 58.9% | 0.54 | 0.36 | 248 |
| sugarcane | 33.9% | 56.8% | 0.42 | 0.35 | 37 |
| rice | not tested | not tested | not tested | not tested | 0 |
| maize | not tested | not tested | not tested | not tested | 6 |
| other_crop | 24.6% | 17.1% | 0.20 | 0.02 | 88 |
| fallow | 67.5% | 36.7% | 0.48 | 0.49 | 215 |

Confusion matrix (rows = true, columns = predicted):

| true \ pred | wheat | mustard | sugarcane | rice | maize | other_crop | fallow |
|---|---|---|---|---|---|---|---|
| wheat | 314 | 67 | 3 | 0 | 4 | 25 | 8 |
| mustard | 58 | 146 | 19 | 0 | 3 | 9 | 13 |
| sugarcane | 1 | 3 | 21 | 0 | 0 | 2 | 10 |
| rice | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| maize | 0 | 0 | 0 | 0 | 6 | 0 | 0 |
| other_crop | 38 | 22 | 3 | 0 | 3 | 15 | 7 |
| fallow | 56 | 52 | 16 | 2 | 0 | 10 | 79 |

Is the confidence meaningful? Accuracy of test fields grouped by the model's top probability:

| Confidence | Fields | Accuracy |
|---|---|---|
| 0.0-0.4 | 295 | 29.1% |
| 0.4-0.6 | 344 | 51.2% |
| 0.6-0.8 | 221 | 80.5% |
| 0.8-1.0 | 155 | 91.0% |

5-fold blocked cross-validation on the training part (used only to choose the model):

- lgb_v1_config_sqrt_weights: accuracy 68.6%, macro F1 0.474
- lgb_regularised_sqrt_weights: accuracy 68.9%, macro F1 0.487
- lgb_regularised_full_weights: accuracy 67.1%, macro F1 0.495
- random_forest_balanced: accuracy 67.4%, macro F1 0.502

Most useful features (model importance): ndmi_d150, evi2_d150, ndvi_d000, evi2_d120, ndvi_d010, ndmi_d160, ndvi_d150, evi2_d130, ndmi_d120, evi2_d160.

## Limits

- Trained on AgriFieldNet (CC-BY-4.0) ground labels from one season only, rabi (winter) 2021-22, in eastern Uttar Pradesh and western Bihar. Other states (Punjab, West Bengal ...), other years and the kharif (monsoon) season were never measured, so treat answers there as guesses.
- Rice and maize are NOT TESTED: the held-out test areas had 0 rice and only 6 maize fields, too few to measure. A 'Rice' or 'Maize' answer is marked 'not tested'. Cotton is not in any free Indian label set we could use, so the model cannot say 'cotton'. Kharif crops are judged only from their rabi signal.
- Prediction uses one 20 m x 20 m Sentinel-2 pixel at the point you pick. Fields smaller than that, mixed fields and field edges are often wrong.
- Cloudy seasons leave gaps in the curve; with fewer than 4 clear dates no prediction is made.
- Probabilities are the model's scores, not calibrated certainty. Check the measured accuracy per class on this page before trusting a label.
- Small test set for minority classes (see 'Test fields'): their scores have wide uncertainty.
