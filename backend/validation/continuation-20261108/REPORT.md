# Dynamic World continuation — 8 November 2026

All 176 frozen development acquisitions, full data audits, support checks and the prescribed 60-epoch CPU experiment are complete. The selected epoch-60 candidate passes every unchanged development gate. **Final qualification is blocked by one frozen input geometry/identity conflict.** All 47 independently available final records have been recovered and audited. No final model scores were computed, no smaller final set was scored, and production weights are unchanged. Overall scientific and operational qualification remains incomplete.

## Development acquisition and audit

`staged-install.json` verifies the preserved Planetary record against the frozen identity, calibration XML, raw/NPZ/label hashes, exact arrays and label CRS/transform. Its three files were installed with exclusive creation; staging and XML remain intact. All 14 remaining development acquisitions were recovered using the saved command (`available-recovery-approved.log`). The earlier sandbox DNS failure is retained separately. `dataset.json` contains all 176 records, in frozen order: 128 training and 48 validation.

`cache-integrity-complete.json` audits all 176 records, replacing no historical evidence: raw/NPZ/label hashes, raw-to-feature/mask/label full-array equality, CRS/affine, exact acquisition identity, masks, duplicates, geography and support. The old 126-record audit remains unchanged. `provenance-audit.json` additionally verifies catalogue identities, unsigned asset URLs and reconstructed integer window hashes. Sources: 104 CDSE, 71 Earth Search, one Planetary Computer; 105 reprocessed acquisitions. Minimum separation from previous geography is 106.777 km and from historical pilot centres 116.840 km.

The first new provenance harness attempt encountered the older `window_source_pixels_sha256` field on one historical record. The corrected harness accepts both recorded schemas and verifies their hashes; no data was changed. Public window hashes do not hash full remote assets. CDSE reflectance follows the provider contract; original provider digital numbers were not downloaded. Grid/identity agreement does not establish annotation accuracy.

Frozen support passed with 122 usable training and 47 usable validation chips. Six training and one validation zero-valid chips remain recorded exclusions. Training class pixels, in other-land/artificial-surface/woody/water order: 1,610,958 / 449,917 / 2,197,248 / 1,148,101. Validation: 677,540 / 193,960 / 871,361 / 499,376. Independent validation regions per class: 38 / 19 / 36 / 18. No unavailable acquisition was converted into a zero-valid placeholder.

Labels are CC-BY-4.0: Dynamic World Project, National Geographic Society, Google and World Resources Institute, funded in part by Gordon and Betty Moore Foundation; source DOI 10.1594/PANGAEA.933475. Retain this attribution and Copernicus Sentinel data attribution/terms. Public archive access does not create a new imagery license. No calibration was invented for another processing baseline.

## Frozen development training and selection

`training-source-manifest.json` and `qa-output/continuation-20261108/training-source/` preserve relevant source before fitting. The experiment’s `training-protocol.json` pins PyTorch 2.15.0, CPU, two threads, seed 20261107, 60 epochs and checkpoints 20/40/60. Training-only normalization, six reflectance bands plus three ratios and a valid-mask channel, fixed 64-pixel crop/augmentation/loss/optimizer recipe were used. Checkpoint selection was maximum validation mean IoU, then balanced accuracy. No retuning followed.

- Epoch 20: accuracy 71.24%, mean IoU 55.38%, balanced accuracy 66.42%, macro F1 67.92%.
- Epoch 40: accuracy 76.89%, mean IoU 63.98%, balanced accuracy 77.97%, macro F1 76.45%.
- Epoch 60: accuracy 80.12%, mean IoU 68.53%, balanced accuracy 80.06%, macro F1 80.24%.

Selected epoch 60 on 2,242,237 validation pixels: **accuracy 80.12%, mean IoU 68.53%, balanced accuracy 80.06%, macro F1 80.24%**. Gates passed: accuracy ≥70%, mean IoU ≥50%, balanced accuracy ≥60%, every class IoU ≥25%, and all frozen support requirements.

- other land: IoU 54.76%, precision 70.31%, recall 71.23%, F1 70.76%; support 677,540 pixels.
- artificial surface: IoU 57.93%, precision 74.61%, recall 72.16%, F1 73.36%; support 193,960 pixels.
- woody vegetation: IoU 64.40%, precision 78.57%, recall 78.12%, F1 78.35%; support 871,361 pixels.
- water: IoU 97.03%, precision 98.25%, recall 98.74%, F1 98.49%; support 499,376 pixels.

Full confusion matrices, every checkpoint’s per-location and per-class metrics, selection hashes and exclusions are in the development `results.json`. Class order is other land, artificial surface, woody vegetation, water; confusion rows are truth and columns are predictions. The artificial-surface group does not separate buildings and roads. Flooded vegetation remains excluded.

2000-draw region-bootstrap 95% intervals, over the 47 distinct validation tiles:

- pixel accuracy: 72.05%–86.92%.
- mean iou: 60.50%–75.15%.
- balanced accuracy: 73.40%–85.37%.
- macro f1: 73.27%–85.13%.

Baselines on exactly the same validation pixels:

- production: accuracy 42.42%, mean IoU 22.99%, balanced accuracy 40.21%, macro F1 33.59%.
- training majority: accuracy 38.86%, mean IoU 9.72%, balanced accuracy 25.00%, macro F1 13.99%.
- prior lcn epoch40: accuracy 73.43%, mean IoU 54.08%, balanced accuracy 66.17%, macro F1 65.47%.

Training took 242.75 seconds; peak process RSS 1482.53 MiB. The supplementary selected-checkpoint CPU forward timings were median 27.65 ms and p95 29.80 ms per 256×256 chip. These are local forward timings, not API or load-test guarantees. Train fitting accuracy was 88.71%; train results are not independent evidence.

`supplement.json` supplies train/validation confusions, complete exclusion counts and validation results grouped by frozen stratum, biome and hemisphere. Descriptive biome results (class composition differs between groups):

- Mediterranean Forests, Woodlands & Scrub: 101,516 pixels, accuracy 83.41%, mean IoU 47.23%.
- Mangroves: 372,911 pixels, accuracy 71.04%, mean IoU 56.85%.
- Tropical & Subtropical Grasslands, Savannas & Shrublands: 189,445 pixels, accuracy 73.99%, mean IoU 55.97%.
- Temperate Grasslands, Savannas & Shrublands: 217,456 pixels, accuracy 74.86%, mean IoU 36.85%.
- Deserts & Xeric Shrublands: 36,775 pixels, accuracy 76.82%, mean IoU 60.66%.
- Temperate Broadleaf & Mixed Forests: 256,664 pixels, accuracy 83.11%, mean IoU 58.25%.
- Tropical & Subtropical Dry Broadleaf Forests: 169,270 pixels, accuracy 68.52%, mean IoU 40.82%.
- Temperate Conifer Forests: 162,431 pixels, accuracy 79.40%, mean IoU 66.97%.
- Montane Grasslands & Shrublands: 194,453 pixels, accuracy 98.13%, mean IoU 50.83%.
- Flooded Grasslands & Savannas: 24,108 pixels, accuracy 62.72%, mean IoU 23.11%.
- Boreal Forests/Taiga: 44,128 pixels, accuracy 99.68%, mean IoU 78.93%.
- Tropical & Subtropical Moist Broadleaf Forests: 244,458 pixels, accuracy 95.03%, mean IoU 67.32%.
- Tropical & Subtropical Coniferous Forests: 170,324 pixels, accuracy 69.22%, mean IoU 24.33%.
- Tundra: 58,298 pixels, accuracy 98.02%, mean IoU 24.55%.

The deliberately class-stratified development sample is not a global population estimate. Expert labels are single-rater and may be incomplete; reprocessed inputs can differ from original annotation imagery. Four grouped classes cannot validate five original RGB classes or individual objects. These are new development results, distinct from the historical 87.98%/62.70% U-Net experiment.

## Final protocol, independent work and precise blocker

`../dynamicworld-final-20261108/protocol.json` and `final-manifest.json` freeze 48 new expert locations, 12 per stratum, before reading their label pixels. Every selected centre is at least 102.326 km from listed prior experiments/pilot centres; final centres are at least 217.901 km apart. The candidate epoch-60 hash, exact inputs, support, unchanged metric gates and one-evaluation rule are pinned. No previously consumed final test was rescored.

One public MGRS tile ended 510 m short of its frozen crop. The unchanged coverage guard stopped acquisition. `final-coverage-diagnostic.json` and `coverage-addendum.json` record recovering the same acquisition through CDSE on the original grid with its real dataMask (24,439 valid pixels); no crop/location/date/tile substitution or synthetic observations. The public writer was intentionally stopped with SIGINT/exit 130 before the provider handoff; this was not a new user pause or application failure. Its completed records and logs remain.

Provider/remaining-acquisition addenda were recorded before final scores: serial CDSE native-grid retrieval with cached public fallback, original combined request caps and timeouts, no processing retries, and continuation only past genuinely unavailable exact inputs. `final-remaining.log` finished independent work with one blocker. Sources for 47 cached final records: 41 CDSE and six Earth Search. `final-cache-integrity.json` and `final-provenance-audit.json` verify every available record’s raw/NPZ/label hashes, full arrays, CRS/transform, exact product identity, catalogue/window provenance, masks and duplicates. All 47 are usable; aggregate class pixels are 869,513 / 80,130 / 703,652 / 439,135. This is an audit of available inputs, not complete final evidence or model scoring.

Blocked frozen ID: **`dw_134.9802838866_48.6065214317-20191002`**. Its product/GEE ID names `53UNP`, whereas `S2_GRID` names `53UMP`. Location/date searches returned no exact `53UNP` product. One additional metadata-only query without a location filter found the exact spacecraft/datatake/orbit/MGRS acquisition in Planetary Computer, clarifying the actual problem:

- Frozen EPSG:32653 crop: easting 497,270–499,830 m; northing 5,382,430–5,384,990 m.
- Exact `53UNP` blue-band asset: easting 499,980–609,780 m; northing 5,290,200–5,400,000 m.
- There is **150 m of horizontal separation and no raster overlap**. The metadata proof and hashes are in `final-input-blocker-proof.json` and `final-exact-tile-diagnostic.json`. No calibration or missing pixel values were inferred from this metadata.

This is a frozen input geometry/identity conflict, not a temporary service outage. A neighbouring `53UMP` product, moved crop, different date/location or invented empty raster would violate the frozen requirements. The 48-record dataset was not assembled; no `evaluation-started.json` or final `results.json` exists. Final candidate accuracy, uncertainty and gates are therefore **not evaluated**. No scoring on 47/48 was performed. Existing final labels consumed during acquisition/support remain reserved and must not be reused for tuning.

## Application verification and scoped changes

Fresh checks: **209 backend tests**, **10 focused script regressions**, frontend lint/TypeScript/geography/Earth texture/production build, fixed-port checks and Python dependency compatibility passed. `checks.json`, `backend-tests.txt` and `script-tests-final-mode.txt` preserve outputs. Upstream warnings remain. Dependency versions did not change; previous advisory audits were retained rather than presented as newly run. `git diff --check` passed.

Chromium, Firefox and WebKit passed all eight routes and eight viewport sizes. Discovery passed partial geography/retry/duplicate names, real touch/reduced-motion and the real CSP API explorer. History-race fixtures passed cancellation and later-report isolation. **13 real API checks**, all **five real browser workflows and JSON downloads**, and all five decoded-image/hash/provenance/metadata inspections passed. Actual mapping history returned 2019–2025 without an optional-history error; regional map features and 212 real London features passed. These are bounded regional/provider checks, not global uptime guarantees or segmentation accuracy evidence.

Fresh screenshots/exports: `qa-output/continuation-20261108/`. The touch globe and real upload result were visually inspected. Real browser workflow seconds: optical 20.082, change 7.066, SAR 4.505, model 3.565, upload 0.351; checks overlapped CPU training and are not controlled latency guarantees. No application-runtime change followed this verification.

Shared acquisition changes only add an explicit final-manifest route and a fixed 48-test-record assembly contract while preserving the default 176-development-record contract. Two regressions cover protocol validation for the explicit manifest and complete final-cache/no-auth assembly with truthful final-label provenance. `preprocessing-unchanged.json` compares the preprocessing/grid/identity function ASTs against the pre-fit source. Baselines, changed-file hashes and scoped patch are in the matching QA baseline, `source-manifest.json` and `changes.patch`. Evidence-only final drivers preserve exact inputs and blockers; no runtime app or dependency was modified.

## Current handoff and remaining work

No acquisition or training writer remains running. Frontend/API/Ollama remain on fixed ports 3000/8004/11434; `services-final.txt` and `processes-final.txt` record ownership. No other project was stopped or changed. No reset, stash, commit, push, deployment, paid service, credential disclosure, model replacement or historical evidence deletion occurred.

Production ONNX SHA-256 remains `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`. The selected research checkpoint is retained under the development experiment with its hash. Development qualification does not justify replacing the current five-class RGB/upload pipeline with a four-class native-10 m six-band candidate. Independent final evidence and complete operational preprocessing/bands/classes/API/UI/installer/report/test integration remain required.

**Do not rerun training, rescore consumed final data, retry the geometric blocker with larger timeouts, substitute a neighbouring tile, or silently score fewer records.** The frozen input conflict cannot be fixed by ordinary service recovery. An authoritative input correction or any prospective new final protocol needs explicit authorization to change the current constraints; preserve both frozen manifests and all consumed-label history. Overall completion is not claimed.
