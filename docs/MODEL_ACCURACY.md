# How accurate are SatQuery's own models?

Checked 14 December 2026; flood risk re-done worldwide 15 December 2026. Every number below comes from data the model was **not** trained or tuned on.
Raw results: [`backend/eval/accuracy/results.json`](../backend/eval/accuracy/results.json).
Script: [`backend/eval/accuracy/run.py`](../backend/eval/accuracy/run.py). Only free data was used (₹0).

## Plain-English summary

| Model (where you see it) | Checked against | Where | Main score | Verdict |
|---|---|---|---|---|
| Ask SatQuery question router (Ask SatQuery page, since 15 Dec 2026) | 55 new questions written before the check (2 sets), never used for tuning | 6 continents; English, misspelt and Hinglish; impossible questions included | right check **53 / 55 (96 %)**, right check **and** place **51 / 55 (93 %)**; old helper 11 / 38 (29 %) | Good |
| Night lights (Night lights page, since 16 Dec 2026) | 11 real events reported by news, the World Bank and research (wars, blackouts, electrification, steady countries) | Ukraine, Sudan, Gaza, Syria, Venezuela, Puerto Rico, Bangladesh, India, Ethiopia, Netherlands, Japan | right direction in **11 / 11**; the old way of averaging got Sudan, Russia and others badly wrong | Good for trends; not exact values |
| City report card (City report page, since 16 Dec 2026) | What is known about each city's growth, and ESA WorldCover 2021 for the level | 13 cities, 6 continents: Lagos, Dhaka, Delhi, Dubai, Cairo, Paris, Tokyo, Jakarta, Houston, São Paulo, Sydney, Nairobi, Tromsø | built-up change in the right direction and size for **12 / 13**; level 4–44 points above WorldCover | Okay: trust the change, not the level |
| Land cover, live model (Land Cover page) | ESA WorldCover 2021, 10 m (official EU map) | 9 **new** places, 8 countries: India (Bhopal, Coimbatore), Vietnam, Ghana, Canada, Turkey, Australia, Poland, Chile | **74.4 %** of pixels agree (per place 60–88 %) | Okay |
| Land cover, older U-Net (not used live any more) | same | same 9 places | 65.7 % (Accra only 16 %) | Weak |
| Flood risk, worldwide v3 (Flood risk page, any country, since 15 Dec 2026) | JRC Global Surface Water, Landsat 1984–2020 (a different record from the one it learnt from) | 7 **held-out** regions: Pakistan, Sudan, Bolivia, USA, Germany, Kerala, Odisha | ranking score **0.78–0.91** in 6 regions, **0.52** in Bolivia (pooled 0.78; 1.0 = perfect, 0.5 = guessing); "very high" seen wet 92 % Kerala, 85 % Sudan, 54 % Odisha, 45 % Pakistan | Okay (weak in flooded forest/grass plains) |
| Flood risk, old India-only v2 (replaced) | same | its own 7 Indian training regions | 0.91; 46 % of "high" area seen wet | Was good at ranking in India, too broad, India only |
| Crop map, worldwide v3 (Farms & crops → Which crop) | Surveyed fields: v2 sources + ESA WorldCereal reference data (EuroCrops / parcel registers, AAFC Canada, INTA Argentina, ADB Pakistan, CIMMYT Nepal, JECAM, FAO WaPOR, Copernicus4GEOGLAM) + 7 more India squares | 12,483 fields, 27 countries | country never seen **40 %** (top 3: 75 %); on v2's 8 countries 45 % (v2: 35 %), India 47 % (v2: 6 %); new area of a known country 48 %; names one crop for ~1 field in 6, right 85 % of those (honest split test) | Weak |
| Crop map, worldwide v2 (replaced by v3) | Surveyed fields: USDA CDL 2023, France RPG 2023, AgriFieldNet India, CropHarvest (Mali, Tanzania, Kenya, Germany, Brazil) | 6,013 fields, 8 countries | new area of a known country **60 %** (top 3: 81 %; when it names one crop: right 80 %, for 35 % of fields); country never seen **35 %** (was 22 %; top 3: 66 %), where it almost always says "not sure" and lists the top 3 | Weak |
| Crop type, old India-only v2 (replaced 15 Dec 2026) | AgriFieldNet ground survey (held-out map blocks) | Uttar Pradesh and Bihar, India, winter 2021-22 | 57 % of 1,015 unseen fields right | Weak |
| Questions about a picture (RSVQA-LR) | official public test set | Netherlands-wide Sentinel-2 images | **75.5 %** of 10,004 questions | Okay |
| Questions about changes (CDVQA) | official public test sets | China (SECOND images) | **68.9 %** (Test), 64.1 % (Test2) | Okay |
| Mixed picture questions (VRSBench VQA) | official public test set | worldwide aerial images | **54.0 %** of 37,409 questions | Weak |
| Picture descriptions (VRSBench captions) | official public test set | worldwide aerial images | CIDEr 0.21, BLEU-4 0.10 | Weak (rough descriptions) |
| Aerial RGB land cover (`landcover.onnx`, benchmark scripts only; uploads removed) | not checked | — | — | Not ours: a ready-made DeepLabV3 model (PUTvision); no free labelled test set matches its 4 classes |

In short: **water and built-up areas are reliable; trees are fair; crops / grass / bare ground and crop types are rough; flood
risk now works in any country and ranks places well in most test regions, but is rough in tropical wetland plains and
"high risk" is still broader than what floods every year.**

## What was checked, and how

### 1. Land cover (fresh check, run for this report)

- **Places**: 9 boxes (0.13° × 0.107°, about 14 × 12 km, the size the app uses), centred on Bhopal, Coimbatore,
  Hanoi, Accra, Toronto, Ankara, Perth, Kraków and Santiago. None of them is in `backend/eval/landcover/places.json`
  (the training and earlier test places), and each is more than 200 km from any of those.
- **Imagery**: Sentinel-2 L2A from 2021 (same year as the truth map), clearest scene(s) in a dry or clear season
  per place, read from Microsoft Planetary Computer. All boxes were 90–100 % cloud-free.
- **Truth**: ESA WorldCover 2021 v200 (CC BY 4.0), 10 m, mapped to the app's four classes the same way as training:
  tree / shrub / mangrove → trees and shrubs; built-up → built-up; water → water; grass, crop, bare, snow, wetland, moss → other land.
- **Grid**: 1440 × 1440 pixels per box (about 10 m, WorldCover's own size). The live model runs exactly the app path
  (`landcover_s2.predict_for_bbox` + the sand fix `sand_is_not_built`).
- **Honest caveats**: WorldCover is itself a model (about 77 % accurate by ESA's own check for v200), so this measures agreement
  with the best free global map, not with ground truth. The boxes are city-centred, so built-up is 59 % of all pixels;
  numbers for farm and forest land are less certain. The live model was **trained** on WorldCover labels in other places,
  so it is checked against the same kind of map, but never on these places.

Pooled over the 9 places (live model, 17.9 million pixels):

| Class | Precision | Recall | F1 | IoU | Share of truth |
|---|---|---|---|---|---|
| Other land (crops, grass, bare) | 0.40 | 0.54 | 0.46 | 0.30 | 13 % |
| Built-up | 0.88 | 0.78 | 0.82 | 0.70 | 59 % |
| Trees and shrubs | 0.64 | 0.68 | 0.66 | 0.50 | 20 % |
| Water | 0.90 | 0.99 | 0.94 | 0.89 | 8 % |

Overall accuracy 74.4 %, macro F1 0.72. Confusion matrix (rows = WorldCover, columns = model; order as above):

```
other   1,295,737    558,040    510,361     35,100
built   1,463,076  8,239,549    815,024     82,596
trees     459,847    614,396  2,402,355     37,870
water       1,480      6,124      7,771  1,396,173
```

Main error: 1.46 million WorldCover built-up pixels called "other land" (parks, yards, bare plots inside cities),
and other land called built-up or trees.

Per place, live model / older U-Net: Bhopal 77.9 / 64.8, Coimbatore 75.5 / 67.2, Hanoi 78.6 / 76.4,
Accra 60.1 / 15.6, Toronto 81.9 / 81.8, Ankara 62.6 / 67.3, Perth 82.0 / 74.0, Kraków 62.4 / 61.3, Santiago 88.3 / 85.4.
The U-Net (trained on Dynamic World) is worse on 8 of 9 places and fails on Accra; it is not used in the live app.

**Tried 15 Dec 2026 to lift the weak "other land" class (₹0, no new training), not shipped:** class re-weighting of the
model's probabilities (other land ×0.8–2.2, built-up and trees ×0.8–1.2) and wider smoothing (3×3, 5×5, 7×7), 189 settings,
chosen only on the model's own 23 held-out test boxes (`eval/landcover/places.json`, split = test; never on the 9 places
above). The best setting raised pixel agreement there from 74.0 % to 75.2 % but **lowered** macro F1 (0.745 → 0.744): it
only moves errors between classes. Using ESA WorldCover itself as a prior would score higher here, but only because the
check *is* WorldCover, so that would be fudging. The live model is unchanged and the numbers above still hold.
Real progress needs more farm / grass / bare training places (a retrain), which is the next step.
The app now says so on the result: when our map agrees with the official map on under 60 % of a box, it tells the person
that for fields, grass and bare ground the official map is usually more reliable.

### 2a. Flood risk, worldwide model v3 (15 Dec 2026 — the one the app uses now)

Owner rule: nothing may be India-only. The India-only grid (section 2 below) was replaced by a model that works anywhere on land.

- **Inputs, read on the fly for any box** (`backend/app/flood_features.py`, all free and global): Copernicus DEM 90 m
  (slope and how low a cell is versus the land within 2 and 15 km), ASF Global HAND 30 m (height above the nearest stream,
  share of ground < 5 m above it, distance to a channel), ESA WorldCover 2021 (crop/built/tree/wetland shares) and WorldClim
  monthly rain (wettest three months and the year). Absolute height above sea level is deliberately left out (it does not
  carry between countries).
- **Labels**: Global Flood Database v1.4 (MODIS, 2000–2018); a ~1 km cell is "flooded" when ≥ 10 % was flood water in any event.
- **Training**: 10 regions of 2° × 2° on 6 continents (Bihar, Assam, Bangladesh, Cambodia, Nigeria, Mozambique, Mississippi,
  Paraná, Tisza, Queensland), LightGBM + isotonic calibration on 5-fold 0.5°-block cross-validation. The five levels
  (very low < 10 %, low 10–20 %, medium 20–50 %, high 50–80 %, very high ≥ 80 %) were fixed before any test.
- **Test**: 7 other regions, never used for training or any choice. Re-run: `FLOOD_DATA_DIR=… python -m ml.flood_global.build`,
  then `python -m ml.flood_global.train` and `python -m eval.accuracy.run flood_global` (about 1.5 h of downloads on a home
  link; training ~5 min; re-training gave identical numbers). Full numbers: `backend/models/flood_global/metrics.json` and
  `results.json → flood_global`.

| Held-out region | vs GFD (same kind of label) ROC-AUC | vs JRC Landsat water ROC-AUC | "Very high" area seen wet (JRC) | "High or very high" seen wet (JRC) |
|---|---|---|---|---|
| Pakistan, Sindh | 0.82 | 0.78 | 45 % | 63 % |
| Sudan, Gezira | 0.85 | 0.83 | 85 % | 46 % |
| Bolivia, Beni | 0.72 | **0.52** | 5 % | 5 % |
| USA, Red River | 0.72 | 0.86 | 100 % (tiny area) | 85 % |
| Germany, Elbe | 0.85 | 0.91 | 12 % | 9 % |
| India, Kerala | 0.95 | 0.83 | 92 % | 70 % |
| India, Odisha | 0.87 | 0.88 | 54 % | 37 % |
| **Pooled** | 0.72 | 0.78 | 18 % | 18 % |

Inside the training regions (cross-validated): ROC-AUC 0.95, "very high" truly flooded 90 %, "high or above" 77 %.
Leaving a whole training region out: 0.69 (Bangladesh) to 0.99 (Nigeria).

Honest notes:
- **Before vs after in India**: the old model scored 0.82 (Kerala) and 0.91 (Odisha) against JRC *on regions it was trained
  on*; the new one scores 0.83 and 0.88 there without ever seeing them. So India stayed about the same, and every other
  country now works.
- **"High" is still broad in places**: in Pakistan and Odisha only about half of "very high" land was seen wet by Landsat;
  Elbe floods are rare (2002, 2013), so Landsat's seasonal water barely shows them.
- **Bolivia (Amazon plains) fails against JRC** (0.52): GFD shows 57 % flooded there, but the water sits under grass and
  forest, which Landsat (and radar) cannot see. Treat results in big tropical wetland plains as rough.
- Pooled scores are lower than per-region ones because regions have very different flood shares (Red River 70 %, Elbe 5 %).
- Not covered: coastal storm surge, flash floods in steep valleys, city drainage floods.

### 2. Flood risk, old India-only v2 (replaced 15 Dec 2026; kept for the record)

- **What the model learnt from**: MODIS flood maps 2000–2018 (Global Flood Database).
- **What it is checked against**: JRC Global Surface Water v1.3 *seasonality* (Landsat, 1984–2020, 30 m) — a different
  satellite and a much longer record. A ~1 km cell counts as "gets flooded" when at least 10 % of it is seasonal water
  (water for 1–11 months of a year). Cells that are mostly permanent water (≥ 50 %) are left out, as in training.
- **Scores used**: the out-of-fold risk grid the app shows (each cell was scored by a model that never saw its ~55 km block).

| Region | Cells | Seasonal-water share | Ranking score (ROC-AUC) | Wet places marked high | High-risk area seen wet |
|---|---|---|---|---|---|
| Assam | 244,799 | 11.6 % | 0.965 | 89 % | 58 % |
| Bihar | 164,525 | 11.8 % | 0.914 | 91 % | 31 % |
| Kerala | 74,050 | 3.2 % | 0.820 | 20 % | 91 % |
| Gujarat | 218,554 | 14.6 % | 0.914 | 67 % | 75 % |
| Eastern UP | 112,146 | 4.6 % | 0.916 | 76 % | 32 % |
| West Bengal | 57,187 | 10.3 % | 0.833 | 79 % | 25 % |
| Odisha | 41,650 | 13.0 % | 0.911 | 76 % | 51 % |
| **All** | **912,911** | **10.8 %** | **0.914** | **79 %** | **46 %** |

Honest notes: seasonal water is not the same thing as a flood (it also counts seasonal lakes, wetlands and flooded rice
fields), and rare big floods that Landsat missed under cloud are not in it — so "high-risk area seen wet" understates real
flood risk. Even so: in Bihar, eastern UP and West Bengal the "high" class is broad (only a quarter to a third was ever seen wet),
and in Kerala the model is cautious (it marks only 20 % of wet places high). The model only covers 7 Indian regions,
so no other country could be checked. The model's own blocked cross-validation (against its training source) is in
[`backend/ml/flood_risk/MODEL_CARD.md`](../backend/ml/flood_risk/MODEL_CARD.md): ROC-AUC 0.962.

### 3a. Crop map, worldwide v3 (the one the app uses now)

Scripts: `backend/eval/crop_world/build_rdm.py` (new labels), `build.py`, `train.py`; numbers in
`backend/eval/crop_world/metrics.json`. Same features, classes, local-crop-mix filter and "not sure – top 3" as v2.

What changed:

1. **More free labelled fields, worldwide.** ESA WorldCereal Reference Data Module, public collections only:
   Austria, Bulgaria, Spain, Poland (EuroCrops / parcel registers), Canada (AAFC), Argentina (INTA), Pakistan
   (ADB), Nepal (CIMMYT), Sri Lanka, Egypt, Rwanda (FAO WaPOR), Senegal, Burkina Faso, Madagascar (JECAM), Ghana,
   Ethiopia, Uganda, Kenya, Tanzania (Copernicus4GEOGLAM), Brazil (LEM+), Indonesia, Uzbekistan, North-East China;
   plus 7 more AgriFieldNet squares in India (10 instead of 3). 12,483 fields in 27 countries (v2: 6,013 in 8).
2. **Bigger trees** (31 leaves, 300 rounds) and countries weighted by the square root of their fields.
3. **Stricter "names one crop" rule.** Target raised to 80 % right. Near a training country the page can use that
   country's own threshold, but only if a split test (threshold picked on half of the country's map boxes, scored
   on the other half) also reached 80 %; otherwise the general threshold (0.75) is used. Countries with their own
   threshold: Brazil, Canada, Kenya, Tanzania, Uzbekistan.

| Test (always on fields left out of training) | v2 | v3 |
|---|---|---|
| Right crop, country never seen (8 countries of v2) | 35.1 % | **44.5 %** |
| Right crop, country never seen (all 27 countries) | – | 40.1 % (top 3: 75 %) |
| India, country never seen | 6 % | **47 %** |
| Right crop, new area of a known country (8 countries of v2) | 59.5 % | 58.3 % |
| Right crop, new area (all 27) | – | 48.3 % (top 3: 82 %) |
| Names one crop, new area: share of fields → right | 35 % → 80 % (threshold picked on the test itself) | 14–17 % → 85 % (honest split test); 14 % → 85 % on v2's 8 countries |
| Names one crop, country never seen | 2 % → 60 % | 2.5 % → 71 % |

Honest reading: the model is clearly better at guessing the crop where it has never been trained (35 → 45 %,
India 6 → 47 %), and when it names one crop it stays right more than 8 times in 10. But it names one crop **less
often** than v2 claimed (about 1 field in 6 instead of 1 in 3): v2's 35 % was measured with the threshold chosen on
the same test, on 8 countries; with 27 countries and an honest split it does not hold. Still weak: Argentina
(8 %), Pakistan (27 %), Mali, Senegal, Uganda, Madagascar, Nepal, and France when it does answer (44 %).
**Verdict: still weak — a rough first guess, not a survey.**

### 3a-old. Crop map, worldwide v2 (16 Dec 2026; replaced by v3)

Script: `backend/eval/crop_world/build.py` (data) and `train.py` (model + tests); numbers in
`backend/eval/crop_world/metrics.json`. Each field gets 12 monthly Sentinel-2 values (greenness, leaf moisture) read by
the same code as the live page, put in calendar order (shifted 6 months south of the equator), plus the local crop mix
from CROPGRIDS (the same world crop maps as the Crop atlas). Classes: maize, wheat/barley, rice, soybean, cotton,
sugarcane, rapeseed, millet/sorghum, other crop, grass/fallow.

What changed from v1 (15 Dec):

1. **Local crop mix as a filter.** The model's answer is multiplied by each crop's share of the local crop mix
   (share^1.5; vegetables/other crops and grass get a fixed share). Crops almost nobody grows in that ~28 km square
   (rice in Kenya's maize belt, soybean in India) drop out.
2. **Smaller, more regularised trees** (15 leaves, ≥ 60 fields per leaf): they carry better to new countries.
3. **Calibrated confidence and an honest "not sure".** Probabilities are temperature-scaled on held-out tests,
   separately for *known areas* (within 300 km of surveyed training fields; leave-box-out test) and *new areas*
   (leave-country-out test). The page names one crop only above the calibrated threshold (0.50) and with at least 6
   clear months; otherwise it says "Not sure — top 3 likely crops: …" and why (far from training fields, cloudy,
   no crop likely enough).
4. **Speed**: the farmland map is read at the same time as the twelve months, and answers are kept on disk (the same box
   and year again is instant).

Tried and not kept: shifting the training curves by ±1–2 months (calendar augmentation: 22–34 %), peak-aligned curves
(23 %), dropping the local-mix inputs (22 %).

Before / after (each country counts the same; "new area" = leave-box-out inside a known country,
"never seen" = leave-one-country-out):

| | v1 (15 Dec) | v2 (16 Dec) |
|---|---|---|
| Right crop, new area of a known country | 60 % | 60 % |
| Right crop, country never seen | 22 % | **35 %** |
| Right crop in the top 3, new area / never seen | not measured | 81 % / 66 % |
| When it names one crop, new area | not calibrated (said "sure" for ~85 %, right ~30–50 %) | right **80 %**, names one for 35 % of fields |
| When it names one crop, country never seen | not calibrated (said "sure" for ~85 %, right ~23 %) | right 60 %, names one for only 2 %: almost always "not sure" + top 3 |
| Time, 1 km farm, first run (measured on a home link) | 13–21 s usually, but 78 s (Kenya) and 96 s (Argentina) when one archive tile was slow | 14–24 s (9 fresh places, real signed-in browser); same box again: 3–4 s |

Speed (1 km farm, 16 Dec 2026, home link, new places never fetched before, timed in the signed-in browser from the
button press to the answer): India Punjab 18 s, Brazil Mato Grosso 16 s, Australia NSW 24 s, Ukraine 17 s, France Beauce
14 s; the same boxes again 3–5 s (answers are kept on disk). The old code took 13–21 s for most places but had no cap:
one slow archive tile made a 1 km farm in Argentina take 96 s and one in Kenya 78 s. Now months still downloading
after 22 s are left out and filled from their neighbours (if that leaves fewer than 6 clear months the page says
"not sure" because of clouds). Bigger boxes are slower (5 km: about 35 s first time).

Per country:

| Country | Fields | New area: right / top 3 / named one → right | Never seen: right / top 3 | Never seen, v1 | Always the local main crop |
|---|---|---|---|---|---|
| United States (9 states) | 2,691 | 36 % / 66 % / 11 % → 74 % | 27 % / 66 % | 29 % | 23 % |
| Germany | 949 | 72 % / 99 % / 44 % → 89 % | 51 % / 89 % | 49 % | 28 % |
| France (4 regions) | 784 | 38 % / 67 % / 24 % → **45 %** | 39 % / 65 % | 39 % | 20 % |
| Mali | 681 | 54 % / 96 % / 10 % → 55 % | 11 % / 41 % | 12 % | 24 % |
| Tanzania (rice only) | 342 | 93 % / 100 % / 77 % → 100 % | 52 % / 99 % | 44 % | 0 % |
| India (UP / Bihar, winter) | 303 | **6 %** / 22 % / never names one | 6 % / 22 % | 8 % | 0 % |
| Kenya (maize only) | 171 | 100 % / 100 % / 100 % → 100 % | 95 % / 100 % | 1 % | 100 % |
| Brazil (pasture, cotton, coffee) | 92 | 79 % / 100 % / 14 % → 100 % | 0 % / 44 % | 0 % | 0 % |

Honest reading: most of the never-seen gain is Kenya (maize only, which the local crop mix gives away); Germany, Tanzania
and the USA are a little better, India and Mali are not. The 80 % "when it names one crop" is a country average: in
France it is only 45 %, so the threshold is not equally safe everywhere. India stays the weakest: its winter crops
(wheat, mustard, fallow) on small fields are confused, so the page now says "not sure" there and shows the top 3
(right crop among them only 22 % of the time). **Verdict: still weak — a rough first guess, not a survey; but it now
says so instead of naming one wrong crop.** Not tested at all: South-East Asia, China, Argentina, Australia. Not done
(no free labels downloaded yet): EuroCrops, ESA WorldCereal, more seasons per country.

### 3. Crop type, old India-only v2 (replaced; kept for the record)

The only free field-survey crop labels for India are AgriFieldNet (UP and Bihar, rabi 2021-22). The model was tested on
10 whole 20 km map blocks it never saw (1,015 fields): 57.2 % accuracy, macro F1 0.41 (always "wheat": 41.5 %).
Per class F1: wheat 0.71, mustard 0.54, fallow 0.48, sugarcane 0.42, other crops 0.20; rice and maize had too few test
fields to measure. Full table: [`docs/CROP_TYPE_MODEL.md`](CROP_TYPE_MODEL.md).

**Why no independent check**: there is no other free, ground-surveyed crop-type label set for India (checked: CropHarvest
has no Indian crop types, ESA WorldCereal is a model-made map, SICKLE needs a request and is non-commercial, EuroCrops and
LUCAS are Europe-only and have different crops and seasons). Testing in another country would mean testing crops and
seasons the model was never built for, which says nothing useful. Re-running the held-out test needs about 1,000 Sentinel-2
time series to be downloaded again (hours on a home connection), so the frozen result is reported as-is.

### 3b. Ask SatQuery: understanding the question (15 Dec 2026)

Ask SatQuery turns a free-text question into one of the modules (flooded now, flood risk, rainy season, field
health, which crop, where a crop grows, land types, greenness today, before / after, radar, night lights, city
report, many places) plus the place and years. It uses fixed word rules (no language model, under a second,
same answer every time, works on the online Space) and OpenStreetMap to look up the place in English.

How it was checked: three question sets in [`backend/eval/ask/`](../backend/eval/ask/), each line = question,
accepted modules, expected place. Score with `python -m eval.ask.score` from `backend/`.

| Set | Questions | Right module | Right module and place |
|---|---|---|---|
| Practice set (used to build the rules) | 38 | 38 (100 %) — the old LLM helper: 11 (29 %) | 38 (100 %) |
| New set 1 (first try, before any fix) | 30 | 28 (93 %) | 27 (90 %) |
| New set 2 (never tuned on) | 25 | 25 (100 %) | 24 (96 %) |
| **Both new sets, first try** | **55** | **53 (96 %)** | **51 (93 %)** |

Misses on the first try: “what is grown in the fields near Kano” (went to City report), “Did the Aral Sea shrink”
(“sea” was not a water word), “flooding in Accra rite now” (the misspelt “rite” was taken as part of the place),
“Is the river Ganges flooding Varanasi today?” (picked Ganges, not Varanasi). The first three are fixed; the last is a
known weak spot: when a question names two places, the first is used. The person always sees the place, dates and
module in a “You asked” box on the result page, and honest refusals explain what can be asked instead.

Speed (real browser, signed in, ports 8153/3153): understanding the question takes about 0.5–2 s (most of it is the
OpenStreetMap place search, cached after the first time). The answer time is the chosen module's own time; see the
PR for the measured list.

### 3c. Night lights: does it see what really happened? (16 Dec 2026)

Night lights is not a trained model: it measures NASA Black Marble brightness (NASA's free daily, moonlight-corrected
night pictures, 6 days a year: 15 Jan, Mar, May, Jul, Sep, Nov, median per pixel). The question is whether its
trends are right. Script: [`backend/eval/nightlights/factcheck.py`](../backend/eval/nightlights/factcheck.py), raw
numbers in `backend/eval/nightlights/results.json` (re-run: `python -m eval.nightlights.factcheck` from `backend/`).

**The fix found by this check.** Before 16 Dec 2026 the "average brightness" counted the faint glow of empty land
(sensor noise, airglow). NASA's daily pictures raised that background level in 2023, so whole-country numbers jumped
for no real reason: Sudan +227 % in 2023 (during its war!), Russia +96 %, the USA +26 %. Now glow below 3 nW/cm²/sr
counts as dark (the same idea NASA's and the World Bank's night-light studies use), and "lit ground" uses the same
level.

| Event (what the world knows) | Expected | SatQuery now | Agrees? |
|---|---|---|---|
| Ukraine, war, strikes on power plants (2021 → 2023) | dimmer | **−75 %** (2022: −74 % in one year) | yes |
| Sudan, civil war since April 2023 (2022 → 2024) | dimmer | **−36 %** | yes |
| Gaza Strip, war since Oct 2023 (2022 → 2024) | dimmer | **−65 %** | yes |
| Syria, war (2012 → 2014) | dimmer | **−61 %** | yes |
| Venezuela, economic collapse, 2019 blackouts (2014 → 2020) | dimmer | **−35 %** | yes |
| Puerto Rico (San Juan), Hurricane Maria, Sep 2017, month by month | blackout | **Oct −61 %, Nov −58 %** flagged | yes |
| Bangladesh, electricity for almost everyone (2013 → 2023) | brighter | **+125 %** | yes |
| India, all villages electrified by 2018 (2013 → 2023) | brighter | **+108 %** | yes |
| Addis Ababa, fast-growing capital (2014 → 2024) | brighter | **+103 %** | yes |
| Netherlands, steady (2016 → 2024) | about the same (±15 %) | **−0.1 %** | yes |
| Japan, steady (2016 → 2024) | about the same (±15 %) | **+2 %** | yes |

**How reliable is it?** Good for the direction and rough size of change over years, and for big blackouts that last
weeks (war, hurricanes). Year-to-year wiggles of about ±10 % are normal noise, so do not read a single small change
as an event. Weak spots: blackouts of only a few days (for example the Texas cold snap, Feb 2021) fall between the
sample days and are missed; the very brightest city centres are capped at 38.2 in free mode; summer nights near the
poles are light, so high-latitude places rely on their darker months; LED street lights look dimmer to the sensor.
Values are for comparing years, not for comparing with other tools.

Speed (first run, 11 years, NASA's free pictures, home link): Netherlands about 4 s, Ukraine / Sudan 8–12 s,
Japan / Venezuela / Bangladesh 19–35 s, India about 46 s, Russia / USA about 30–45 s; any repeat is 1–2 s (cached).

### 3d. City report card: does it see what really happened? (16 Dec 2026)

What the page uses (details: [CITY_REPORT.md](CITY_REPORT.md)): built-up land, trees, water and farmland from the
Esri / Impact Observatory 10 m yearly land map (2017–2023, the same map maker every year); pictures, green plants and
summer ground heat from merged, cloud-free Landsat pictures taken around the same dry month each year; night lights
and flood risk from the very same functions as the Night lights and Floods pages (so their numbers agree).

**Why not our own land model?** Tried first (₹0): our Sentinel-2 land model run on Landsat pictures called far too
little built-up land (Paris 32 % vs WorldCover 75 %, Dubai 8 % vs 34 %, Delhi 33 % vs 55 %): 30 m Landsat pixels mix
roofs and trees in a way the model never learnt. The old City report's own rule (NDBI) was worse: built-up *fell* in
Delhi (−8.5) and Paris (−5.8) between 2020 and 2025, Dubai's desert counted as 63–74 % built-up, and cloud read as
water (Dhaka 2025: 100 % water at −123 °C; Sydney 2025: 86 % water). Those reports scored Sydney 100/100 and Lagos 95.

Fact check (script `backend/eval/cityreport/factcheck.py`, results `backend/eval/cityreport/results.json`):
built-up share 2017 → 2023 on the same boxes the app uses, against what is known.

| City | Known | 2017 | 2023 | Change | WorldCover 2021 | Map 2021 | Right? |
|---|---|---|---|---|---|---|---|
| Dhaka | one of the fastest-growing megacities | 61.7 % | 73.1 % | **+11.4** | 37.8 % | 70.6 % | yes |
| Lagos | fast growth (Lekki, Ikorodu) | 53.5 % | 62.7 % | **+9.2** | 54.9 % | 61.4 % | yes |
| Dubai | new districts (Dubai South, MBR City) | 34.4 % | 42.9 % | **+8.5** | 33.8 % | 39.0 % | yes |
| Cairo | dense, slow edge growth | 71.4 % | 75.1 % | +3.7 | 71.0 % | 74.6 % | yes |
| Nairobi | growing | 73.4 % | 76.8 % | +3.4 | 43.4 % | 75.9 % | yes |
| Delhi (core box) | core already built; growth is outside the box | 71.3 % | 73.9 % | +2.6 | 54.8 % | 74.3 % | yes |
| Houston | suburban growth at the west edge | 89.3 % | 90.5 % | +1.2 | 45.9 % | 90.0 % | yes |
| Jakarta | dense core | 85.5 % | 86.5 % | +1.0 | 76.2 % | 86.1 % | yes |
| Paris | fully built, stable | 91.3 % | 91.6 % | +0.3 | 75.9 % | 91.7 % | yes |
| Tokyo | fully built, stable | 89.4 % | 89.6 % | +0.2 | 81.7 % | 89.7 % | yes |
| São Paulo | dense, stable | 93.4 % | 93.5 % | +0.1 | 82.8 % | 93.4 % | yes |
| Sydney | stable inner city | 76.4 % | 75.9 % | −0.5 | 46.5 % | 76.0 % | yes |
| Tromsø | small Arctic town, stable | 42.5 % | 44.1 % | +1.6 | 17.2 % | 41.8 % | **no** (expected within ±1) |

Rule fixed before looking: "grows" = at least +2 points; "small" = −1 to +4; "flat" = within ±1. **12 / 13 right.**
Flood risk in the report (same as the Floods page): Jakarta 44 % and Dhaka 78 % of land high or very high, Paris 0 %;
but Houston only 1 % — the model is about river floods, not hurricane rain flooding streets (Harvey 2017), which it says.

Honest notes:
- **The level is high.** The map counts gardens and tree-lined suburbs as built-up: 4–16 points above WorldCover in
  dense cities, 30–44 points in green suburbs (Houston, Dhaka, Sydney, Nairobi). Trees are undercounted the same way.
  Year-to-year **changes** come from one map maker and are the reliable part.
- **Green plants and heat follow the weather.** Every year is compared around the same dry month, but one wet May
  (Delhi 2023) still shows +20 points of green plants and −7 °C. So they count little in the score.
- **Years:** the land map covers 2017–2023; other years are moved in and the page says so. Pictures go back to 1985.
- **Small or Arctic towns** (Tromsø) are rough: few pixels, low sun, the night-light record is weak at 69° N.

Speed (first run, home link ~1 MB/s, 2018 → 2023): Paris 33 s, São Paulo 31 s, Nairobi 30 s, Sydney 29 s, Delhi 29 s,
Jakarta 28 s, Tokyo 27 s, Dubai 36 s, Tromsø 22 s, Lagos 77 s and Cairo 115 s (cloudy or on the edge of two satellite
tracks, so up to 8 pictures a year); any repeat of the same city and years is under 2 s. A first-ever flood-risk run that
takes longer than a minute is left out with a note instead of holding the report back.

### 4. Picture question and caption models (existing frozen public tests, not re-run)

These were scored once on the official test splits after all choices were frozen (predictions saved before answers were read).
Evidence and protocols: [`docs/VALIDATION_INDEX.md`](VALIDATION_INDEX.md) and
[`backend/validation/BENCHMARK_STATUS.md`](../backend/validation/BENCHMARK_STATUS.md).
RSVQA-LR 75.46 % (presence 90.5 %, rural/urban 83 %, count 69.5 %, comparison 68.5 %); CDVQA 68.87 % / 64.11 %;
VRSBench VQA 54.02 % (count 39 %, position 36 %, existence 88 %); VRSBench captions CIDEr 0.208, BLEU-4 0.103.
These tests use aerial and Sentinel-2 images from the benchmarks' own areas; how well they transfer to live
Sentinel-2 views elsewhere is **not measured** (there is no free labelled question set for that).

## How to re-run

From `backend/` with the project's Python environment:

```bash
python -m eval.accuracy.run landcover   # ~25 min, a few hundred MB read, one box at a time
python -m eval.accuracy.run flood       # ~3 min, reads JRC map windows only
python -m eval.accuracy.run summary     # copies the frozen results of the other models
```

Results are written to `backend/eval/accuracy/results.json` (a finished place is skipped on a re-run; delete the file to
start fresh). Nothing large is saved. Only Microsoft Planetary Computer (free, anonymous) is used; the Copernicus
processing quota is never touched. Newer imagery can make small differences (±1–2 points) if a scene is reprocessed.

Data credits: ESA WorldCover 2021 (© ESA WorldCover project, CC BY 4.0); JRC Global Surface Water (EC JRC/Google, Pekel et al. 2016);
Copernicus Sentinel-2 data 2021; AgriFieldNet (Radiant Earth & IDinsight, CC BY 4.0).
