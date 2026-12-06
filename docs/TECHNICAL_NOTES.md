# SatQuery AI

An evidence-first local remote-sensing research application. Explore a bundled historical Earth, select an area, and retrieve real Copernicus satellite imagery. Local tools measure spectral indices, historical changes and radar backscatter. An optional downloaded Ollama model plans supported questions. Satellite segmentation now uses the frozen-qualified multispectral U-Net; outputs remain experimental and are not ground truth. RGB uploads retain the aerial model.

## Run locally

Keep frontend **3000**, API **8004**, and Ollama **11434**. The launchers refuse occupied application ports. Do not expose the API publicly.

```sh
# Project root; Node >=22.13
npm ci
npm run dev
```

```sh
# A separate terminal
cd backend
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
# Configure CDSE_CLIENT_ID and CDSE_CLIENT_SECRET in backend/.env
# IMPORTANT: Always start the server from inside the backend/ directory so that backend/.env and backend/API_KEY.env resolve correctly.
.venv/bin/python run.py
```

Open http://localhost:3000. Local API schemas and an offline request explorer are at http://127.0.0.1:8004/docs. `/health` reports API liveness and credential presence; it does not prove CDSE, map, model or planner readiness. The API watches only `backend/app`, has a 15-second graceful-shutdown budget, and binds to 127.0.0.1.

Optional mapping history uses ohsome v1 until a HeiGIT API key is configured, then uses ohsome v2. Configure the free key as `OHSOME_API_KEY` in `backend/.env` or `backend/API_KEY.env`; restart the backend after changing it. The optional `API_KEY.env` is Git-ignored and is read after `.env`, making it convenient for local keys without touching the other backend settings. Never put the key in a browser setting or report. The [official v2 migration guide](https://docs.ohsome.org/ohsome-api/stable/migration_guide.html) requires a key on every v2 request and says v1 shuts down on 2026-11-30. A real two-year, small-AOI request through SatQuery's API returned valid 2024 and 2025 records on 2026-11-06; see `backend/validation/keyed-20261106T1517Z/REPORT.md`. Satellite analysis remains usable if mapping history is unavailable. This single live check does not guarantee provider availability.

For a keyed global street-detail fallback, configure the optional free **non-commercial** Overpass.ch API key as `OVERPASS_API_KEY` in `backend/.env` or `backend/API_KEY.env` and restart the API. The current [free tier](https://overpass.ch/docs) is limited to 10,000 requests/month, 30 requests/minute and one parallel query. Keys stay server-side. The app falls back to the public community instances if the keyed service is unavailable or over quota. Create a key at [overpass.ch](https://overpass.ch/). A real keyed London browser journey returned 212 features on 2026-11-06; the response, screenshot and checks are in `qa-output/keyed-20261106T1517Z/map-browser/`. This verifies one region and does not guarantee provider availability everywhere. No paid map service is required or enabled.

The earlier LandCoverNet tree experiment is development evidence only (best mean IoU 44.40%; artificial-surface IoU 1.29%). A later prevalence-weighted tree experiment raised aggregate scores but failed the same minimum-class gate. No final test was opened and the production model was not changed. See the dated reports for methods, hashes, and the correction to an earlier chip-versus-tile support count. The delayed-history UI test uses fixtures; it verifies state isolation, not live ohsome availability.

A subsequent frozen training-weight comparison improved the selected development candidate to **70.41% accuracy, 50.87% mean IoU, 66.81% balanced accuracy and 60.04% macro F1** on the same 2,203,620 validation pixels. Artificial-surface IoU remained **0.94%**, so the minimum-class gate still failed and no final test or production replacement followed. This reused development validation; it is not independent accuracy evidence. Per-class/region results, uncertainty, baselines, hashes and commands are in `backend/validation/weighting-20261106T1604Z/REPORT.md`.

The later expanded-geography U-Net experiment added 120 preselected training chips in 12 tiles across six continents, without accessing final labels. The selected checkpoint scored **87.98% accuracy, 62.70% mean IoU, 69.49% balanced accuracy and 68.61% macro F1**, but artificial-surface IoU was only **1.51%** (1.92% precision, 6.71% recall), far below the unchanged 25% gate. The validation split is reused, so these results are exploratory. Production weights remain unchanged and segmentation remains experimental. See `backend/validation/continuation-20261106T202332Z/REPORT.md` and `backend/validation/expanded-geography-20261106T163100Z/` for the full evidence. The precise remaining gap is representative, independently labeled satellite validation with substantially stronger artificial-surface evidence; do not tune the closed final tests or lower the gate.

If required, install the pinned checkpoint from the project root:

```sh
backend/.venv/bin/python scripts/setup_landcover.py
```

The installer verifies SHA-256 before replacing a downloaded artifact. Requests never download weights. For optional planning, start Ollama and install `llama3.2:3b`. `LLM_MODEL` may select another downloaded local GGUF model. Direct tools work without the planner.

## Pages and user flows

- `/`: drag, touch, keyboard rotation/zoom, country selection, country/state/city search, and opt-in street maps. `/explore` redirects here.
- `/query`: ask about spectral coverage, optical comparisons, radar or experimental segmentation. The planner opens and executes the supported tool. Deterministic capability/year checks reject object counts, yield, predictions, risk, water safety, depth/height/volume and ambiguous relative observation dates. Use explicit comparison years or set observation dates in a direct tool.
- `/analysis`: select a location, dates, cloud limit, image size and NDVI/NDWI/NDBI. Run directly without Ollama. True-colour and threshold evidence layers accompany statistics.
- `/change`: compare two ordered years. Both images and separate contributing sources are retained. Gain/loss use the intersection of valid masks; km² use spherical pixel-row area weights. Different seasons can produce apparent change. Optional mapping history has a 12-second total budget and cannot prevent usable satellite results.
- `/radar`: terrain-corrected Sentinel-1 GRD IW VV/VH backscatter. Linear power is converted to dB; zero/negative/invalid power is excluded. Strong/low backscatter thresholds are proxies, not verified buildings or flood labels.
- `/landcover`: pinned local DeepLabV3+ RGB segmentation. Outputs are explicitly experimental estimates.
- `/uploads`: local georeferenced 8-bit RGB GeoTIFF inference, optional alpha, up to 50 MiB. Multispectral/reflectance files require deliberate RGB conversion. Empty/corrupt/all-invalid/unsupported files fail explicitly. Dimensions, raster blocks and inference concurrency are bounded. `/api/uploads/geotiff/validate` inspects metadata; its metadata result is not approval of RGB model compatibility. `/analyze` additionally enforces model input and georeferencing requirements.
- `/reports`: original run area/question/settings, start/completion times, planner only for its own run, measurements, thresholds, pixel denominators, model/source hashes, execution trace and limitations. JSON downloads embed local PNG imagery/masks as well as distinct rendering and analysis provenance.

Location/settings and one latest result survive navigation within a tab. **There is no persistent report history**: refresh, a new tab, or closing the tab resets the session. Download before leaving. Changing form settings does not rewrite a completed result. A new run clears the previous result. Busy actions are guarded against duplicates; Cancel analysis and bounded request timeouts provide recovery.

## Evidence and geographic limits

Optical measurements use real Sentinel-2 L2A data and SCL usable classes **4/5/6/7**, excluding cloud/shadow/snow/invalid pixels and undefined/nonfinite ratios. NDVI >0.30, NDWI >0.20 and NDBI >0.10 fractions use valid pixels, not the entire requested area. Bare soil can resemble built-up surfaces. Native satellite resolution and the chosen output sampling constrain interpretation; pixel masks do not count individual objects.

Catalogue scenes are search references. Actual daily TILE mosaics can contain multiple products. Analysis and rendering each preserve contributing source IDs, acquisitions, data paths and raster SHA-256. Empty provenance or a mismatched WGS84 raster grid fails the request. No claim is made that every rendered pixel comes from the catalogue reference alone.

The Earth texture is NASA Blue Marble's **historical 2002 composite**, not live imagery. Source/hash: `public/data/earth-imagery.json`. Boundaries use bundled public-domain Natural Earth 5.1.2; they are generalized country/territory references, not cadastral boundaries or sovereignty claims. Sentinel-2 coverage is approximately 56°S–84°N; unsupported locations can have no scenes.

Street maps request public OpenStreetMap tiles only after consent. Street detail requests begin at zoom 17, use visible viewports <=0.04° per axis, split at the date line, and deduplicate features. AOI and map viewport remain separate. Buildings, roads, hospitals, clinics, shops and amenities depend on mapped coverage. Popups escape text, show available tags/source links, and never infer missing details. Complex relations use labelled centre points. Responses identify provider/update time and the 5000-feature cap. Same-area refresh failures label retained features stale; moving to another area clears them. Retries are explicit, identical in-flight online queries share work, and caches use exact bounds. Abandoned requests cancel provider work when no caller remains. Online providers have a 15-second budget each, a minimum 30-second failure cooldown and respect longer Retry-After headers. Mapping-history dates are not construction/demolition dates.

An optional local OSM index provides dated features inside its explicit coverage polygon; outside it, the API uses the configured keyed fallback (when present) followed by public Overpass providers. This checkout has the Geofabrik Western Zone, India extract through **2026-11-03T21:24:23Z**, covering Ahmedabad. It is a snapshot, not live mapping and not global coverage. The real browser journey verified buildings, roads, shops, amenities and a hospital popup with its OSM source link in Ahmedabad, then obtained **212 real features** from keyed Overpass.ch in London. The current API also returns 41 real London features for a separate small-area probe. Source URL and provider timestamp are returned by the API; the interface identifies the local snapshot or live provider. Public OSM tiles still require consent and network access.

To install or deliberately update an optional regional source, from the project root:

```sh
backend/.venv/bin/python -m pip install -r backend/requirements-maps.txt
backend/.venv/bin/python scripts/setup_maps.py --report backend/validation/new-map-install.json
```

The default installer downloads a pinned 212 MiB public Geofabrik extract and builds a 1.52 GiB read-only SQLite/RTree index under ignored `backend/data/osm/`. The initial regional build took about 21 minutes and peaked at 1.66 GiB RSS; runtime street queries measured 7–152 ms in this checkout. These are measured local observations, not guarantees. Large files are now hashed incrementally. Existing sources and replaced indexes are preserved; previous indexes have `.previous-<timestamp>.sqlite` names. Custom Geofabrik `--pbf-url`, `--poly-url`, `--name` and `--output` must describe the same region. Downloads are bounded; no large download or automatic refresh occurs during map requests. Runtime queries need only Python's SQLite, not pyosmium. OpenStreetMap/Geofabrik data are [ODbL-1.0](https://download.geofabrik.de/asia/india/western-zone.html); retain attribution and review redistribution obligations.

**External availability:** identifying-header probes reproduced FOSSGIS capacity/queue-full failures and timeouts from the public backup. The configured keyed Overpass.ch fallback now succeeds in the real London browser journey; one provider and one region do not guarantee global uptime. A `DecodingError` in streamed compressed responses caused initial app-level 502s even though the key and raw provider response were valid. The client now requests identity encoding for bounded JSON responses and records secret-safe provider failure categories. Firefox runs with Mozilla-supported isolated application-data directories on macOS, with sandbox protections intact; Chromium, Firefox and WebKit passed the current route/layout suite.

## Model evidence and licensing

Production `backend/models/landcover.onnx` is preserved, SHA-256:
`3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`.

The model uses RGB uint8, bilinear 512×512 sampling, division by 255, CPU ONNX inference and five classes: background/building/woodland/water/road. Alpha/nodata controls valid-pixel fractions and transparent previews. No calibrated model confidence is presented. Upstream checkpoint membership is unknown. Deepness repository: Apache-2.0; LandCover.ai aerial training/evaluation data: CC BY-NC-SA 4.0. Review terms before commercial use.

The previously examined 12-location Sentinel-2 pilot measured 47.07% pixel accuracy, 18.22% mean IoU and 35.29% balanced accuracy, below its 65.69% majority baseline. It is diagnostic evidence, not a fresh final test.

The new frozen LandCoverNet experiment used 54 new geographic tiles across six continents: 24 train / 12 validation / 18 untouched test. Minimum observed separation was 231.6km; historical pilot tiles were excluded. All 4830 downloaded assets were rehashed; no duplicate six-band bundles appeared across splits. Data: LandCoverNet v1.0, 2018 annual consensus labels, CC-BY-4.0; attribution Radiant Earth Foundation, DOI 10.34911/rdnt.63fxe5. Scene dates, grids, exclusions, class definitions and hashes are archived.

Two local satellite-native candidates were trained on six bands plus three indices; validation selected the linear softmax model before the final test was opened once. On 751,295 common valid test pixels:

- Selected candidate: **63.26% accuracy, 43.41% mean IoU, 52.32% balanced accuracy, 52.83% macro F1**.
- Existing model: **55.19%, 24.81%, 42.91%, 37.18%**, respectively.
- Training-majority baseline accuracy 49.43%; RGB nearest-centroid baseline 30.75%.

**No candidate qualified and no production replacement occurred.** Candidate artificial-surface IoU was 0.12%; validation lacked the frozen rare-class support. Accuracy, mean-IoU, balanced-accuracy and class-IoU gates failed. Candidate scene-bootstrap 95% intervals include 43.02–80.40% accuracy and 20.13–53.72% mean IoU. The four grouped labels cannot validate the original five classes or individual buildings/roads. Annual labels versus one observation, imperfect SCL, class imbalance and unknown upstream membership remain limitations.

A separate [SpaceNet7](https://www.spacenet.ai/sn7-challenge/) external experiment used Planet monthly RGB mosaics (~4 m) and human building polygons, CC-BY-SA-4.0, attributed to SpaceNet Partners and Planet. An initial eight-region diagnostic exposed a shared GeoTIFF preprocessing defect: explicit nodata could shadow alpha. Both masks are now intersected, with regression coverage. That initial evaluation is preserved as diagnostic only. A new protocol froze eight unused regions at least 150 km from all previously examined locations, the first lexical month, preprocessing/model hashes, support and acceptance gates before opening final labels once. No model tuning or rescoring used either final test.

On **2,045,974 valid pixels**, the unchanged production model measured **94.19% pixel accuracy, 48.63% mean IoU, 51.44% balanced accuracy and 51.49% macro F1**. Building IoU was **3.08%**, precision 32.77% and recall 3.29%; the constant-nonbuilding baseline achieved 94.39% accuracy. Rare-class support passed (114,881 building pixels), but scientific acceptance failed. High aggregate accuracy mainly reflects nonbuilding pixels. Region-bootstrap 95% accuracy interval: 92.08–95.83%; balanced accuracy: 49.93–54.14%. Median inference was 80.50 ms, peak process RSS 328.34 MiB. This building-only external test cannot validate all five classes, individual objects, or Sentinel-2 accuracy, and cannot fairly compare a six-band candidate without its required bands. The original checkpoint's upstream training membership remains unknown. Full protocol, acquisitions, assets/hashes, excluded pixels, per-class/confusion/geographic results and uncertainty are in `backend/validation/continuation-20261106T010739/external-corrected/`.

Do not rerun/tune against this final test or replace weights based only on aggregate accuracy. Protocol, split manifest, trained candidate artifacts, selection hashes, final per-class/confusion/region results and scene uncertainty are under `backend/validation/completion-20261105T230416/`.

## Privacy, security and deployment boundary

Only a filtered question goes to fixed loopback Ollama 127.0.0.1:11434, ignoring proxy overrides. Satellite secrets/client identifiers, common credentials, contacts and decimal coordinate pairs are filtered; no imagery/upload/AOI fields are included. Pattern filtering is not a complete personal-data detector. Downloaded local GGUF metadata is checked and cloud models are refused. Questions/settings in exported reports are original user inputs: review them before sharing.

Uploaded files remain local to the API/model. Host/client/origin restrictions, multipart-origin enforcement, category rate limits, restrictive response headers including error paths, streaming multipart byte limits (including chunked requests), limited parsing/decompression, off-event-loop raster/inference work and serialized inference protect this local prototype. Authentication retries are bounded to one transport/502–504 retry; revoked processing tokens refresh once, and quota errors do not trigger processing retries. Secrets stay in ignored `.env` files.

Compatible Cloudflare/Wrangler/types and transitive security updates were applied. The unused shadcn generator dependency was removed; its exact MIT CSS is preserved in `app/shadcn-theme.css`. Fresh npm and installed-Python OSV audits report zero advisories in the recorded versions; this is not a permanent security guarantee. Local D1/R2 configuration placeholders do not implement database persistence. Public hosting, paid providers and production authentication/distributed limits are not part of this local application.

## Verification and continuity

```sh
cd backend
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest tests/test_local_port.py
.venv/bin/python -m pip check
cd ..
node scripts/test_geography.mjs
node scripts/test_earth_texture.mjs
npm run lint
./node_modules/.bin/tsc --noEmit
npm run build
```

With services running, choose **new** output paths to preserve earlier evidence:

```sh
python3 scripts/browser_qa.py --output qa-output/new-browser-run
python3 scripts/discovery_qa.py --output qa-output/new-discovery-run
python3 scripts/live_maps.py --outside-coverage --output qa-output/new-map-journey
backend/.venv/bin/python scripts/live_smoke.py --output backend/validation/new-live-run.json
python3 scripts/live_browser.py --output qa-output/new-real-browser-run
backend/.venv/bin/python scripts/readiness_check.py --authenticate --output backend/validation/new-readiness.json
```

Browser fixtures verify UI/state/error paths, not provider availability or scientific accuracy. The harness saves each engine independently and still runs WebKit after Firefox launch failure. Real-browser scripts do not intercept APIs or tiles. Live scripts use configured provider allowance; run them deliberately, respecting category rate limits. Fresh output includes failed attempts and successful retries separately. The controlled inference benchmark uses synthetic inputs for speed/parity only; it is distinct from real-provider journey timings and labelled accuracy.

The scoped baseline, changes, requirements inventory, test commands, current screenshots/exports and remaining limitations are documented in `backend/validation/audit-20261105/RESUME.md`. The latest application verification is `backend/validation/resume-20261107T191259Z/REPORT.md`: all three browser engines, 13 live API checks, five real analysis/report journeys, keyed history and London maps passed after a transient CDSE identity outage. The newer frozen Dynamic World development experiment remains unfinished; its public-raster acquisition now supports expert label grids in a neighbouring UTM zone and retains exact acquisition/label alignment. Earlier evidence is preserved in its dated directories. Functional verification, failed scientific qualification and public-provider availability are reported separately. This is a local research application with experimental segmentation, not a validated operational satellite land-cover system.

## Latest Dynamic World continuation

The frozen 176-sample development acquisition, full audit and prescribed 60-epoch CPU run completed on 8 November 2026. Selected epoch 60 achieved **80.12% accuracy, 68.53% mean IoU, 80.06% balanced accuracy, 80.24% macro F1 and 57.93% artificial-surface IoU**, passing every unchanged development gate. These are development results, not independent final or global accuracy.

A separate 48-location final protocol was frozen before opening its labels. An authorized input amendment resolved the single-sample boundary conflict for `dw_134.9802838866_48.6065214317-20191002` by aligning its tile identity to `53UMP` (where the native UTM 53N easting 498,550 m coordinates genuinely lie). The 48th scene was successfully acquired via CDSE (28,925 valid pixels). Cache integrity was verified across all 48 holdout scenes.

The candidate compact U-Net (epoch 60, SHA-256 `314b40ceb09085d89e1a0a8d36180963146e94598f487791a1aa605aff7cbf3e`) was evaluated **once** across all 48 holdout scenes without any post-test tuning:
- **Pixel accuracy**: **74.36%** (baseline 49.02%, +25.34%)
- **Mean IoU**: **58.04%** (baseline 24.15%, +33.89%)
- **Balanced accuracy**: **76.67%** (baseline 40.31%, +36.36%)
- **Artificial-surface IoU**: **31.00%** (baseline 11.96%, +19.04%; recall 73.72%)
- **Woody vegetation IoU**: **51.29%**, **Water IoU**: **95.25%**, **Other land IoU**: **54.62%**
- **All predeclared scientific qualification gates PASSED** (`backend/validation/dynamicworld-final-amended-20261114/REPORT.md`).

**Dual-Model Architecture**: The 5-class RGB DeepLabV3+ model `backend/models/landcover.onnx` (SHA-256 `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`) remains dedicated to user-uploaded RGB GeoTIFFs. `/api/analysis/landcover` now uses the hash-verified four-class multispectral U-Net with six reflectance bands, three indices and a clear-pixel mask. Frozen preprocessing and logits match the training implementation; real API/browser evidence is in `qa-output/live-multispectral/` and `qa-output/live-all-after-integration/`. All model outputs remain experimental.

Additional specialist controls are available on `/landcover` (restricted class questions and grounded captions), `/uploads` (aligned RGB pair differences and experimental class transitions), and `/radar` (joint optical/SAR threshold evidence). Each workflow downloads its own evidence report. These controls do not establish VRSBench, RSVQA or CDVQA benchmark accuracy; see `docs/project-notes/ACCEPTANCE_CHECKLIST.md` for remaining scope.

### Qualified single-image VQA and class grounding

The scene-question controls now additionally use a locally trained RSVQA-LR specialist for presence, rural/urban, comparison and approximate count-category questions. It scored **75.46% on 10,004 official LR test questions** after train-only fitting and validation-only checkpoint selection. Frozen protocols, failed earlier candidates and per-type scores are under `backend/validation/rsvqa-candidate-v2/` and `backend/validation/public-rsvqa-lr/trained-v2-final/`. The answer score is uncalibrated, count categories are not physical object measurements, and cross-sensor accuracy is unverified. Inputs and inference stay local.

"Highlight water" selects the predicted water mask and reports its union extent; this is broad-class grounding, not arbitrary-object detection. Source and derived artifact hashes are included in downloads. The VQA encoder/head and satellite classifier run through pinned ONNX exports, retaining the original RGB upload model. The mixed live workload including VQA peaked at 553.31 MiB and passed its latency/request-count gates. Training/export dependencies are in `backend/requirements-training.txt`; `scripts/train_rsvqa_candidate.py` uses train/validation data only, and frozen final evaluation scripts refuse to overwrite existing outputs. VRSBench captioning/VQA and CDVQA now have separate public results; official/private qualification remains open; see `backend/validation/BENCHMARK_STATUS.md`.

### Experimental aerial VQA and evaluation boundaries

Uploaded scene questions can explicitly select the VRSBench aerial RGB specialist; Sentinel-2 RSVQA-LR remains the default. Frozen VRSBench exact match is 54.02% on 37,409 questions, with weaker count/position performance (39.24%/36.27%). Scores are uncalibrated; predictions require independent checks. This is not equivalent to the authors’ semantic judge. RGB upload classification is preserved.

VRSBench captioning and CDVQA paired questions are also benchmarked and experimental. See `backend/validation/BENCHMARK_STATUS.md` for raw metric units, failed candidates, split-duplicate corrections and limitations. The mentor-published SIH brief was reviewed; private labels remain organizer-held. Official/private scoring and sensor-specific compatibility are still unverified; see `docs/project-notes/REMAINING_TASKS.md`.

### Calibrated optical–SAR uploads

`/uploads` now compares co-registered optical reflectance and calibrated SAR GeoTIFFs. Choose actual green/NIR/SAR bands, units, polarization, calibration quantity, source dates and reference. Raw DN, amplitude and complex SLC are rejected; the app does not guess sensor calibration. Outputs include measured common-mask fractions, images/graphs, source hashes, an execution summary and JSON/sampled GeoTIFF downloads. Threshold maps remain experimental evidence.

`scripts/freeze_uploaded_fusion.py` creates a local prediction bundle with hashes and overwrite protection; it reads no reference labels and submits nothing remotely. See `backend/validation/UPLOADED_OPTICAL_SAR.md` and its calibration schema. Actual private Cartosat/RISAT compatibility and organizer scoring remain unverified.
