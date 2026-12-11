# SatQuery AI

Ask questions about real satellite imagery of any place on Earth and get answers backed by evidence.

SatQuery AI fetches live **Sentinel-2** (optical) and **Sentinel-1** (radar) data from the European Copernicus programme. It measures vegetation, water and built-up surfaces, compares years, and runs local AI models. Every answer shows the images, the numbers and the exact satellite sources it came from.

![Demo: asking "Has vegetation decreased in Ahmedabad since 2019?" opens Historical Change with before/after Sentinel-2 images and the measured NDVI result](docs/media/satquery-demo.gif)

![Optical analysis of Ahmedabad: true-colour Sentinel-2 image beside an NDVI vegetation highlight](docs/screenshots/optical-analysis.png)

## What you can do

| Module | What it does |
|---|---|
| **Home** | Spin the globe, then pick a country → state (India) or city. Or draw your own area on the map. |
| **AI Query** | Ask in plain English, for example "Has vegetation decreased in Ahmedabad since 2019?". Strict rules plus a local AI model pick the right tool, then the app runs it. |
| **Optical Analysis** | Measure vegetation (NDVI), water (NDWI) or built-up surfaces (NDBI) from Sentinel-2. |
| **Historical Change** | Compare two years side by side. Shows gain and loss in km². |
| **SAR Radar** | Sentinel-1 radar, which sees through clouds and at night. One date: water / flood signal, calm water, vegetation-like signal, rough surfaces, ships or boats, oil-slick-like calm patches at sea. Two dates (FROM vs TO): flood extent change, forest loss, new construction, crop growth / harvest, ground surface change. Each answer has a %, a findings map and an honest caveat. |
| **DL Land Cover** | A deep-learning model that maps water, trees, built-up and other land. |
| **Flood risk** | A gradient-boosting model trained on 2000–2018 satellite flood maps: risk map, % high-risk land and top reasons for four India sample regions. Statistical risk, not a forecast. See [the model card](backend/ml/flood_risk/MODEL_CARD.md). |
| **GeoTIFF Uploads** | Analyse your own image: ask questions, get a caption, compare two images. |
| **Reports & Evidence** | Every run is saved automatically in your browser. Reopen it, download it as JSON, or delete it. |

## Screenshots

| Historical change (2019 → 2025) | SAR radar |
|---|---|
| ![Before and after Sentinel-2 images of Ahmedabad](docs/screenshots/historical-change.png) | ![Sentinel-1 radar backscatter image](docs/screenshots/sar-radar.png) |
| **DL land cover** | **Saved history** |
| ![Land-cover class map beside the source image](docs/screenshots/land-cover.png) | ![Reports page listing saved runs](docs/screenshots/reports-history.png) |

## How it works

```mermaid
flowchart LR
    U[User] -->|question or settings| FE[React frontend<br/>vinext + Leaflet + Recharts]
    FE -->|JSON over HTTP| API[FastAPI backend]
    API -->|plain-language question| LLM[Ollama planner<br/>llama3.2:3b, local]
    LLM -->|chosen tool + parameters| API
    API -->|scene search| STAC[Copernicus STAC catalogue]
    API -->|bands, masks, mosaics| SH[Sentinel Hub Process API<br/>Sentinel-2 L2A, Sentinel-1 GRD]
    API --> IDX[Index maths<br/>NDVI / NDWI / NDBI / dB]
    API --> ML[ONNX models<br/>U-Net, VQA, captions, change QA]
    API -->|optional| OSM[OpenStreetMap / ohsome]
    API -->|images + measurements + provenance| FE
    FE -->|auto-save| DB[(Browser IndexedDB<br/>run history)]
    API -.->|SATQUERY_DEMO=1| DEMO[(Recorded real run<br/>backend/demo)]
```

1. You choose an area and dates (or ask a question, and the local planner chooses the tool).
2. The backend finds matching satellite scenes, then requests exactly the bands it needs. Clouds are masked, and gaps are filled from nearby dates.
3. Measurements come straight from pixels. AI models run locally through ONNX Runtime.
4. Every result carries its **provenance**: scene IDs, acquisition dates and raster SHA-256 hashes.

## Model results

Scores are on held-out test sets that were never used for training or model selection. The **baseline** column is what you get without looking at the image at all (always answering the most common training answer for that question type, or the majority class), so the gap shows what the model actually learned.

| Task | Model | Test data | Result | Baseline (no image) | Evidence |
|---|---|---|---|---|---|
| Land cover (4 classes) | Multispectral U-Net | 48-scene frozen holdout | 74.4% pixel accuracy · 58.0% mean IoU | 49.0% · 24.2% | [report](backend/validation/dynamicworld-final-amended-20261114/REPORT.md) |
| Visual question answering | ResNet18 features + language fusion | RSVQA-LR, 10,004 questions | **75.5%** accuracy | 57.5% | [results](backend/validation/rsvqa-lr-final-v2/results.json) |
| Aerial visual QA | VRSBench specialist | 37,409 questions | 54.0% exact match | 31.0% | [results](backend/validation/vrs-vqa-final-v1/results.json) |
| Change question answering | CDVQA specialist | Test 39,686 / Test2 31,036 questions | 68.9% / 64.1% | 50.8% / 45.6% | [results](backend/validation/cdvqa-final-v1/results.json) |
| Image captioning | Image-conditioned decoder | VRSBench, 9,350 images | BLEU-4 0.103 · CIDEr 0.208 · METEOR 0.178 | not measured | [results](backend/validation/vrs-caption-final-v2-deduplicated/results.json) |

Question-answering baselines come from [`scripts/answer_prior_baselines.py`](scripts/answer_prior_baselines.py) (answer priors fitted on the training split only, scored with the same exact-match rule; output in [`answer-prior-baselines.json`](backend/validation/answer-prior-baselines.json)). The RSVQA-LR score can be re-checked from the tracked per-question predictions. Captioning scores are modest: the captions are short and generic, so treat them as rough descriptions.

The separate RGB model used for **uploaded** GeoTIFFs is weaker: on an external building test its building IoU was only 3.1% (it mostly predicts "not building"), so upload land-cover results are rough estimates. Details in [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md).

**Known weaknesses:** counting and position questions score lowest, and building detection is the weakest land-cover class. The app warns about these in its answers. Full evidence: [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md).

## Planner accuracy (question → tool)

The AI Query page turns a plain-English question into a tool, an index and comparison years. [`backend/eval/eval_planner.py`](backend/eval/eval_planner.py) scores it. An answer counts as correct only if the tool, the index and both years are all right; for an out-of-scope question, only a refusal is correct.

How the work is split: deterministic rules decide whether a question is supported, which tool to use, and the years. They also pick the index whenever the question names one (vegetation, water, buildings). The local LLM is a second check that can refuse a question, and it chooses the index only when the wording does not say (for example "Is the city expanding?"). The rules are there on purpose, so a small local model cannot invent tools or years.

### 210-question benchmark (public-dataset questions + paraphrases + adversarial)

[`planner_benchmark.json`](backend/eval/planner_benchmark.json) is built by [`build_benchmark.py`](backend/eval/build_benchmark.py). Every item records its source and licence:

| Source | Items | Licence |
|---|---|---|
| [RSVQA-LR](https://zenodo.org/records/6344334) test questions (presence, count, comparison, rural/urban), used verbatim | 66 | CC BY 4.0 |
| [CDVQA](https://github.com/YZHJessica/CDVQA) test change questions, two comparison years appended | 26 | no licence file; cited research benchmark |
| Hand-written paraphrases of supported requests | 39 | this repo |
| Hand-written adversarial / out-of-scope (counting, prediction, depth, injection, bad years, mixed classes...) | 39 | this repo |
| The original 40 questions | 40 | this repo |

Expected answers follow a written rubric (stored in the file), not the planner's output. Items are split 50/50 into **dev** and **holdout** by a hash of the text. Planner fixes were made looking only at dev failures; holdout failures were never printed while fixing.

| Planner | Split | Accuracy | Supported correct | Refusal precision | Refusal recall |
|---|---|---|---|---|---|
| Rules only, before fixes¹ | dev / holdout | 79.1% / 79.0% | 42/48 · 37/45 | 0.90 / 0.86 | 0.73 / 0.76 |
| Rules only, after fixes (CI) | dev / holdout | 95.5% / **92.0%** | 48/49 · 41/45 | 1.00 / 0.94 | 0.93 / 0.93 |
| Rules + local `llama3.2:3b` | dev / holdout | 96.4% / **92.0%** | 48/49 · 41/45 | 0.98 / 0.93 | 0.95 / 0.93 |

¹ Before one label correction: "Has vegetation changed?" was first labelled "refuse", but with no years the app intentionally uses the years selected in the UI, so it is a supported change question.

All 210 with the LLM: 94.3% (refusal precision 0.956, recall 0.940); first pass 113 s on an Apple M4 (questions the rules refuse never reach the LLM). The dev→holdout gap (≈4 points) is the honest estimate of how much the fixes were fitted to dev. Weakest categories (LLM run): RSVQA presence 84% (e.g. "village green" is planned as vegetation though the rubric calls it a land use), RSVQA count 82% ("What is the amount of ..." is not recognised as counting), adversarial 95% ("Is there a road next to the river?" gets water coverage). Per-category numbers: [`results-benchmark-live.json`](backend/eval/results-benchmark-live.json), [`results-benchmark-rules.json`](backend/eval/results-benchmark-rules.json).

Real bugs this benchmark found and fixed: counting phrased as "how many" / "number of" / "more X than Y" was answered with coverage; "non-vegetated ground" was measured as vegetation; common words (farmland, grass, meadow, scrub, cropland) were refused.

Caveat: the rubric and the paraphrase/adversarial items were still written by the project author, and the public items are template questions. It is a fairer test than the original 40, not an independent one.

### Original 40 questions

| Planner | Overall | Supported questions correct | Unsupported refused | Median time |
|---|---|---|---|---|
| Rule grounding only (offline, runs in CI) | 97.5% | 26/27 | 13/13 | <1 ms |
| Full planner: rules + local `llama3.2:3b` | **100%** | 27/27 | 13/13 | 0.78 s |

Measured on 2026-12-07 ([raw results](backend/eval/)). Repeat questions are cached: asking all 40 again took 11 ms instead of 29 s.

```sh
cd backend && .venv/bin/python eval/eval_planner.py                       # original 40, offline
cd backend && .venv/bin/python eval/eval_planner.py --benchmark           # 210 questions, offline
cd backend && .venv/bin/python eval/eval_planner.py --benchmark --live    # needs Ollama
```

## Try it without keys (demo mode)

Demo mode replays one **recorded real run** (central Ahmedabad, Sentinel-2/Sentinel-1, recorded 2026-12-07 with [`backend/scripts/record_demo.py`](backend/scripts/record_demo.py)). It needs no Copernicus account and no Ollama. A yellow **Demo mode** bar appears on every page, and every replayed API response carries `X-SatQuery-Demo: 1`. Features that were not recorded (optical + radar pairing, scene questions, mapping history) say "not available in demo mode" instead of calling live services. Whatever area you pick, the results shown are the Ahmedabad sample. GeoTIFF uploads still run the real local models if the weights are installed.

```sh
npm ci && npm run dev &                                                     # 1. frontend on :3000
cd backend && python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt   # 2. backend deps
SATQUERY_DEMO=1 .venv/bin/python run.py                                     # 3. API on :8004 in demo mode
```

Open http://localhost:3000, pick any place, go to **AI Query** and press one of the suggested questions.

**Hosting the demo for free:** [`deploy/huggingface/`](deploy/huggingface/) is a ready Docker build for Hugging Face Spaces (demo mode, no keys, one public port). Step-by-step guide: [docs/DEPLOY_HF.md](docs/DEPLOY_HF.md).

## Accounts, admin and reports

Every page needs a signed-in user (except Sign in / Sign up). Users, sessions and
saved reports live in `backend/data/satquery.sqlite3` (git-ignored; override with
`SATQUERY_DB_PATH`). Passwords are hashed with scrypt; the session is an HttpOnly,
SameSite cookie, every write needs the session's CSRF token, and sign-in is
rate-limited. Each user sees only their own reports (Open, Download PDF, Delete).

Create the local admin account once (the password is never stored in the code):

```bash
cd backend
SATQUERY_ADMIN_PASSWORD='choose-a-password' .venv/bin/python -m app.accounts create-admin --email admin@satquery.local
```

Running it again resets that account's password. Alternatively set
`SATQUERY_ADMIN_EMAIL` and `SATQUERY_ADMIN_PASSWORD` in `backend/.env`; the admin is
created on first start if none exists. The admin sees **Admin** in the sidebar
(users, their report counts, delete user). Demo mode (`SATQUERY_DEMO=1`) needs no
sign-in and keeps reports only in the browser tab.

## Quick start

You need **Node 22.13+**, **Python 3.11**, and a free [Copernicus Data Space](https://dataspace.copernicus.eu/) account.

```sh
# 1. Frontend (terminal 1)
npm ci
npm run dev                      # http://localhost:3000

# 2. Backend (terminal 2)
cd backend
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env             # add CDSE_CLIENT_ID and CDSE_CLIENT_SECRET
.venv/bin/python run.py          # http://127.0.0.1:8004
```

**Or with Docker** (needs `backend/.env` filled in, as above):

```sh
docker compose up --build        # frontend :3000, API :8004 (published on 127.0.0.1 only)
```

The API container reaches Ollama on your computer through `host.docker.internal`. Trained weights in `backend/models/` are mounted read-only, not baked into the image.

Optional extras:

- **AI Query planner:** install [Ollama](https://ollama.com/) and run `ollama pull llama3.2:3b`.
- **Land-cover weights:** `backend/.venv/bin/python scripts/setup_landcover.py`.

Ports are fixed: frontend **3000**, API **8004**, Ollama **11434**. The API listens only on your own computer.

## When the Copernicus key fails or expires

The app does not go dead: a banner explains that satellite runs are paused, while
saved reports, uploads, the map and demo mode keep working.

**Admin → Copernicus satellite key** shows whether the key works, which key is in use
(last 4 characters only), when it last worked, the last failure and its expiry date.
To replace a key without editing files or restarting:

1. At dataspace.copernicus.eu open the Sentinel Hub dashboard → User settings →
   OAuth clients and create a new client. Copy the id and secret (shown once) and
   note the expiry date.
2. On the Admin page paste the client id and secret, optionally the expiry date, and
   press **Test and save key**. SatQuery signs in to Copernicus with it first and only
   saves a key that works; it is used for the next request.

The secret is encrypted (Fernet) before it is stored in the database, is never sent
to a browser and is never logged. The encryption passphrase comes from
`SATQUERY_SECRET_KEY` (set it to any long random text; on a local install a file
`backend/data/.satquery_secret` is generated if it is missing). Hosted deploys must
set `SATQUERY_SECRET_KEY` as a secret, otherwise saving keys from the page stays
off and you update `CDSE_CLIENT_ID` / `CDSE_CLIENT_SECRET` there instead. If an
expiry date is set, every page shows a reminder banner from 14 days before it.

## Backup imagery providers (when Copernicus processing is used up)

Copernicus Sentinel Hub has a monthly free processing allowance. When it is used up (or the key
fails, or Sentinel Hub is down / times out), SatQuery reads **the same Copernicus Sentinel data**
from free public archives instead, automatically:

| Order | Provider | Data | Account |
| --- | --- | --- | --- |
| 1 | Copernicus Data Space (Sentinel Hub) | Sentinel-2 L2A, Sentinel-1 GRD (gamma0 terrain) | your key |
| 2 | Microsoft Planetary Computer | `sentinel-2-l2a`, `sentinel-1-rtc` | none (anonymous SAS token) |
| 3 | Element84 Earth Search (AWS Open Data) | `sentinel-2-l2a` COGs (optical only) | none |

How it works (`backend/app/providers.py`): only the selected box is read from the Cloud-Optimised
GeoTIFFs (HTTP range requests; an overview when the output is coarser than 10 m), reprojected onto
the exact WGS84 grid Sentinel Hub would return, and mosaicked the same way — optical:
least-cloudy scene first, only clear pixels (scene classes 4–7), radar: most recent first. The
question logic, thresholds, pictures and answers are unchanged. Every result says which provider
answered ("Imagery via Microsoft Planetary Computer (Copernicus Sentinel data)"), also in saved
reports and the PDF. Downloaded windows are cached in memory, so the picture and the analysis of one
run share downloads. The status banner says analyses still work via the backup provider.

**Radar thresholds.** Sentinel Hub is asked for `GAMMA0_TERRAIN` backscatter orthorectified with
the Copernicus 30 m DEM; Planetary Computer `sentinel-1-rtc` is also radiometrically
terrain-corrected gamma0 (linear power, Copernicus DEM GLO-30). Both are converted with
`10·log10` to dB, so the existing dB thresholds apply unchanged; live comparisons are in the PR
that added this feature.

**Admin → Imagery providers** lets an admin change the order or force one provider.

**Sharp, zoomable pictures.** Result pictures are rendered at native 10 m resolution from the COG
archives (up to 4096 px a side). Click a picture to open it on the map at its real place: zoom in
until single 10 m pixels show (drawn as sharp squares, not blurred), with the highlight layer on top
(toggle + opacity slider).

Terms: Copernicus Sentinel data are free and open (attribution "Contains modified Copernicus
Sentinel data"); Planetary Computer and Earth Search are free public mirrors of that data.

## Good to know

- **Picture sharpness:** each picture is 512 or 1024 pixels wide, whatever the area. The settings show the detail you get ("about N m per pixel"). Sentinel-2's sharpest is 10 m, so for crisp streets and fields choose 1024 and an area up to about 10 km across. Click any picture for full screen with zoom (buttons or mouse wheel).

- **Area size:** one analysis covers at most **2° × 2° (~220 km)**. That limit comes from satellite processing. Small countries and states are analysed in full. For large ones (like India), pick a state or city, or draw an area.
- **Dates:** a search window can be at most 366 days. Longer ranges automatically use the most recent 366 days, and the app tells you.
- **Clouds:** the *Maximum cloud cover* slider filters out cloudy photos. Remaining clouds are masked, and gaps are filled from nearby dates.
- **AI models are estimates.** Measured indices (NDVI, NDWI, NDBI, radar dB) come straight from satellite pixels. Model outputs (land cover, image Q&A, captions) can be wrong, and counting answers are unreliable. Accuracy figures are in the technical notes.
- **Demo mode is a replay**, not analysis: one fixed area and date, labelled on screen.
- **No automated browser tests.** Backend logic has 300+ tests; the UI is checked by lint, type check, a production build (all in CI) and manual use.
- **Mapping history** (OpenStreetMap building counts in Historical Change) needs a free HeiGIT key (`OHSOME_API_KEY`) since the keyless service closed on 2026-11-30. Satellite results work without it.
- **History stays in your browser.** It survives refreshes but is not synced anywhere. Download a report to share it.

## Project layout

```
app/          pages (one folder per module)
components/   UI components; satquery-provider.tsx holds app state
lib/          geography, area descriptions, saved history
backend/app/  FastAPI service: Copernicus access, analysis, models
backend/tests/  300+ automated tests (cd backend && .venv/bin/python -m pytest -q)
backend/eval/   planner accuracy benchmark (question → tool)
backend/demo/   recorded real run replayed by demo mode
backend/validation/  frozen evaluation evidence (index: docs/VALIDATION_INDEX.md)
deploy/huggingface/  free hosted demo build (docs/DEPLOY_HF.md)
.github/      CI: backend tests, lint, type check and geography checks on every push
scripts/      dataset download, training, evaluation and QA tools
docs/         technical notes, accuracy evidence and limitations
```

## More detail

Which evaluation folders matter: [docs/VALIDATION_INDEX.md](docs/VALIDATION_INDEX.md).

See [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md) for model accuracy, validation evidence, map data sources, licences and every known limitation.

Data: Copernicus Sentinel data (ESA). Maps: © OpenStreetMap contributors (ODbL). Globe: NASA Blue Marble. Boundaries: Natural Earth. Local-script place names ("Ahmedabad (અમદાવાદ)"): GeoNames (geonames.org, CC BY 4.0), added by `backend/scripts/build_local_names.py`.
