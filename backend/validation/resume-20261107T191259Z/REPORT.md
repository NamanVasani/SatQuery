# Current checkout continuation — 7 November 2026 UTC

Status: application verification passed within the checks below; scientific qualification remains incomplete. Frozen development-data acquisition is running. This is not a whole-project completion claim.

## Preserved baseline and scope

Source snapshot: `qa-output/resume-20261107T191259Z/baseline/`. `baseline.json` lists source hashes; `status-before.txt` preserves the dirty worktree status. No secrets, models or datasets were copied into the baseline. An initial snapshot under backend validation caused duplicate pytest collection; it was moved to QA output before rerunning the normal suite successfully.

Repairs:

- `scripts/recover_dynamicworld_cog.py`: expert label grids can use a neighbouring UTM zone. The previous strict CRS equality rejected a real matching acquisition. Nearest-neighbour WarpedVRT sampling now preserves the frozen 256×256 label CRS/transform, rejects uncovered crops, and records source CRS and hashes of aligned windows. No label/crop/class/mask/split/gate change.
- `scripts/live_smoke.py`: a failure after successful checks previously left JSON status `in_progress`. It now finalizes `failed`, retains completed observations, excludes exception messages that might contain secrets, and refuses to overwrite earlier output.
- Regression coverage: `scripts/test_recover_dynamicworld_cog.py` and `scripts/test_live_smoke.py`. Source hashes: `source-manifest.json`.

No application runtime, production model or package changes in this continuation. The production ONNX remains SHA-256 `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4` (`model-integrity.json`).

## Current verification

- Backend: `.venv/bin/python -m pytest -q` from backend → **209 passed, 29 warnings** (`pytest.txt`). `test_local_port.py` and `pip check` passed (`local-port.txt`, `pip-check.txt`).
- Script regressions: `backend/.venv/bin/python -m pytest -q scripts/test_live_smoke.py scripts/test_recover_dynamicworld_cog.py scripts/test_expand_landcover_training.py` → **8 passed** (`script-tests-final.txt`; includes new exact-acquisition fallback/cache/authentication regressions).
- Frontend: `npm run lint`, `./node_modules/.bin/tsc --noEmit`, `node scripts/test_geography.mjs`, `node scripts/test_earth_texture.mjs`, `npm run build` passed. Existing upstream build/sourcemap/deprecation warnings remain. No runtime frontend changes followed these checks.
- `python3 scripts/browser_qa.py --output qa-output/resume-20261107T191259Z/browser-approved`: Chromium, Firefox and WebKit passed all eight routes at eight viewport sizes, with fixture analyses, exports and recovery. Initial sandbox launch failures are separately preserved in `qa-output/resume-20261107T191259Z/browser`; the approved run retained normal browser sandbox protections.
- `python3 scripts/discovery_qa.py --output qa-output/resume-20261107T191259Z/discovery`: fresh mobile/touch/reduced-motion, partial geographic data, duplicate city names, retry and actual CSP API explorer checks passed.
- `python3 scripts/history_race_qa.py --output qa-output/resume-20261107T191259Z/history-race`: delayed-history cancellation and clean later-run metadata/export passed; fixtures, not provider availability.
- `python3 scripts/live_maps.py --outside-coverage --output qa-output/resume-20261107T191259Z/maps`: real public tiles, dated Ahmedabad features/popups, panning/AOI isolation, **212 real London features**, and regional return passed. A Playwright `Target closed` teardown warning remains recorded; journey assertions passed. These regions do not establish universal provider uptime.
- One actual `/api/infrastructure/history` request returned HTTP **200**, all five metrics for 2024 and 2025, in **1.42 seconds** (`ohsome-live.json`). The old missing-key blocker is superseded.
- `backend/.venv/bin/python scripts/live_smoke.py --output backend/validation/resume-20261107T191259Z/live-smoke-provider-recovered.json`: **13 real checks passed**, including four local planner cases, optical, four image renders, change, SAR/render, production segmentation and upload. Earlier attempts failed at CDSE authentication and remain preserved. `readiness.json` isolates a connection timeout to the identity host while STAC, local API/frontend/Ollama were reachable; it is point-in-time failure evidence, superseded for the later successful workflows.
- A real same-tab optical run returned HTTP **200**, followed by local upload and a clean report (`qa-output/resume-20261107T191259Z/provider-recovery/result.json`). No stale optical result or plan attached to the upload report. This run did not reproduce the preceding provider failure; failure UI coverage is provided by fixtures and backend regressions.
- `python3 scripts/verify_derived_reports.py --only-uploads --source qa-output/verification-20261106T100000Z/live-browser/source.tif --output qa-output/resume-20261107T191259Z/upload-report`: real local inference/report completed in **0.55 seconds**, with exact raw/preview/mask hashes. The TIFF is a preserved input, not a reused output/screenshot.
- Fresh `npm audit --json`: **0 advisories** (`npm-audit.json`). Installed Python OSV scan: **0 vulnerable packages / 50 packages** (`python-osv.json`).

Fresh browser screenshots and downloaded reports are under the matching QA directory. Mobile globe and real upload/report screenshots were visually inspected.

## Ongoing scientific work

The latest completed historical U-Net experiment remains **87.98% accuracy, 62.70% mean IoU, 69.49% balanced accuracy, 68.61% macro F1** on reused development validation; artificial-surface IoU **1.51%** failed the unchanged 25% class gate. No qualified model or replacement is claimed.

The newer Dynamic World experiment at `../dynamicworld-20261107T0353Z/` has a frozen 176-sample development-only manifest, with genuinely new geography, expert labels and unchanged support/selection/gates. Its label license and attribution are documented by the [official Dynamic World training-data page](https://www.dynamicworld.app/about/index.html). Public acquisition uses the [official Earth Search API](https://earth-search.aws.element84.com/v1).

Initial audit verified the raw/NPZ/label hashes and finite array/support consistency of all **99 cached samples** (`dataset-integrity.json`). The next exact public acquisition exposed the neighbouring-UTM bug; after repair it recovered **53,915 valid pixels**. `acquisition-resume-addendum.json` freezes the additional public-catalogue/window request budget before remaining acquisition outcomes. `recover_frozen.py` processes the same missing samples serially, with no retries or location replacement; `public-recovery.log` preserves outcomes. Empty-valid chips remain recorded exclusions. No final-test labels were accessed, no development scores computed yet, and no training started before complete acquisition/support checks.

## Service ownership, rollback and resume

Frontend is the existing PID 28081 on 3000; only the SatQuery API was started, supervisor 6929 / worker 6938 on loopback 8004; existing Ollama PID 892 stays on 11434. No NHL or other-project processes were changed. Startup used `.venv/bin/python run.py` in backend after supported sandbox approval.

To run manually: project root `npm run dev`; backend `.venv/bin/python run.py`; optional local Ollama at 11434. Select a location, use a direct tool or supported question, download the report before refresh. No persistent history or database deployment is implied.

Rollback only the six scoped script/test files using their snapshots/`source-manifest.json`; preserve all later user edits, datasets and evidence. Do not reset/stash the worktree. No model rollback is needed because it was never replaced.

Resume: inspect `public-recovery.log` and the acquisition process before starting another writer. Once all 176 records exist, assemble `dataset.json`, run the frozen support checks, freeze the detailed training script hash, and train/select only if support qualifies. If an exact acquisition is unavailable, preserve it as a blocker and do not choose easier geography. Do not open any final test unless development qualifies and a genuinely untouched final protocol/split is frozen first.

## Further verification and acquisition checkpoint

All five real browser modes and actual JSON downloads passed in `qa-output/resume-20261107T191259Z/live-browser/`, with no JavaScript errors. Journey seconds: optical11.089/change6.577/SAR4.054/model3.546/upload0.348. `scripts/inspect_reports.py` passed all five decoded-image/hash/provenance checks in the adjacent `report-inspection/` directory. The change export contains complete optional history and no optional-history error.

Public recovery supplied 15 new records including the first cross-UTM repair; CDSE subsequently supplied six acquisitions including a 2017 acquisition absent from the public catalogue. At the following acquisition CDSE had no exact match; a new authentication attempt timed out. The integrated driver now tries the existing bounded public recovery only for an absent exact catalogue match, validates complete cached public catalogues, and defers authentication until a private request actually needs it. This avoids a private-authentication dependency for already-cached public recovery. Acceptance criteria and geography remain unchanged. Integrated source hashes are in `source-manifest.json`; tests passed8. There are currently120/176 cached samples; no training/final test started. Active recovery output is now `public-recovery-after-cdse.log`; older processes have exited. Inspect this current process before starting another writer.

## User-requested pause

Work is paused; acquisition was intentionally stopped with SIGINT. See PAUSED.md and completion-state.json for the authoritative final checkpoint:161main-cache records plus1hash-verified staged Planetary acquisition;14more acquisitions remain after staging is installed. No training or final test opened. The longer30sidentity diagnostic still timed out; no application timeout was relaxed. Read the PAUSED.md resume sequence instead of earlier in-progress process/log notes above.
