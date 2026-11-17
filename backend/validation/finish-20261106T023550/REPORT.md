# SatQuery-AI verified handoff — 6 November 2026

This report supersedes the paused checkpoint and earlier blocker statements. It separates functioning local application flows, scientific qualification and external availability. It does **not** claim reliable satellite segmentation or universally available public mapping services.

## Scope and preservation

Repository: `/Users/namanvasani/Desktop/PROJECT/SatQuery-AI`. Read the route/API/component/provider inventory in `inventory.json` and observable acceptance/evidence links in `requirements.json`. All eight application pages, the legacy redirect, 15 explicit API routes, shared state, imagery/model pipelines and operational dependencies are inventoried. Generic unused UI widgets are compile/lint covered, not represented as individually browser-tested product flows.

Scoped baselines are preserved in `qa-output/completion-20261105T230416/baseline` (initial source), `qa-output/continuation-20261106T010739/baseline` (before continuation), and this run's `baseline` directory. The final `source-manifest.json` and `changes.patch` compare continuation work against its captured baseline, including new files; previous patches remain intact. No secrets, model weights or datasets were copied into source baselines. Existing uncommitted/untracked work was preserved. No reset, stash, commit, push, remote publication, paid service or other-project process changes occurred.

## Repairs completed

The preceding completion pass repaired planner capability/year grounding and secret/identifier/coordinate filtering; duplicate/cancellation/late-response handling; immutable completed-run metadata and plan ownership; report PNG artifacts and distinct raw/derived hashes; geography partial loading and ambiguous labels; spectral/SAR provenance, grid, invalid-value and valid-denominator checks; latitude-weighted change area; bounded multipart/decompression and off-loop raster work; token recovery, restrictive error headers, offline API docs and dependency vulnerabilities. SCL usable classes remain 4/5/6/7. Reports remain one latest in-memory session result.

This continuation additionally completed:

- Firefox on macOS uses Mozilla-supported isolated application-data directories. Chromium, Firefox and WebKit all run; no security protections were disabled.
- Actual Overpass diagnostics now use the application's identifying headers. A prior default-user-agent 406 was not equivalent evidence. Capacity/queue-full and backup timeouts were reproduced. Provider requests have bounded 15-second budgets, at least 30-second failure cooldowns, Retry-After handling and cancellation when all subscribers leave. API disconnect handling no longer hangs failed requests.
- An optional real Geofabrik ODbL regional SQLite/RTree index serves covered street details locally, with exact coverage, acquisition time, source URL/hash, cap and truncation metadata. This checkout contains Western Zone India through 2026-11-03T21:24:23Z. Outside coverage retains honest bounded online failure. Cached features cannot masquerade as current data for another location.
- The map installer isolates custom URL caches, streams hashes, uses unique temporary paths and atomically preserves replaced indexes. Tiny real PBF installation/rollback tests run with pyosmium. Viewport limits tolerate floating-point roundoff at exactly .04 degrees while rejecting larger bounds. The AOI rectangle cannot intercept feature clicks. Desktop popup controls no longer cover tags/source links.
- Explicit GeoTIFF nodata no longer disables alpha exclusion: shared preprocessing intersects both. Regression tests cover the real external-dataset defect. Satellite/upload inference share this behavior. Production weights remain unchanged.
- The final discovery pass found that vegetation/water keywords could route requests for predictions, water safety, depth and relative dates into unsupported measurements. Deterministic rejection now occurs before the LLM. Six new regressions and a 36-case live evaluation verify routing, index and exact comparison years.
- Browser map harnesses now wait for actual response completion and settled zooms, handle aborted response bodies, allow bounded cold imports, and verify popup fields are not covered. Preserved failed attempts distinguish harness errors from application/provider failures.

## Applied-checkout verification

From `backend/`:

- `.venv/bin/python -m pytest -q`: **196 passed, 29 warnings**, `pytest-applied-final.txt`. Warnings include deliberate malformed/nodata fixtures and upstream deprecations; none are hidden failures.
- `.venv/bin/python test_local_port.py`: **1 passed**, `port.txt`.
- `.venv/bin/python -m pip check`: no broken requirements, `pip.txt`.

From the project root:

- `node scripts/test_geography.mjs`: passed, `geography-final.txt`.
- `node scripts/test_earth_texture.mjs`: passed, `texture.txt`.
- `npm run lint`: passed, `lint-final.txt`.
- `./node_modules/.bin/tsc --noEmit`: passed, `typescript-final.txt`.
- `npm run build`: passed after the popup CSS repair, `build-final.txt`. Vinext's static route-classification warning remains recorded; it is not a failed build.
- `npm audit --json`: zero advisories across 455 dependencies, `npm-audit.json`.
- `backend/.venv/bin/python scripts/dependency_osv.py --output backend/validation/finish-20261106T023550/python-osv.json`: 50 installed Python packages, zero reported vulnerabilities. This is a dated advisory check, not a permanent security guarantee.

Browser commands (system `python3` has Playwright; the backend venv does not):

- `python3 scripts/browser_qa.py --output qa-output/finish-20261106T023550/browser-readable-popup`: Chromium/Firefox/WebKit passed all eight routes and eight sizes (1440×1000, 1366×768, 1280×720, 1024×768, 820×1180, 390×844, 320×568, 844×390). Fixtures exercise consent, geometry, direct/planned actions, stale/failed/partial states, duplicate/cancel/retry, navigation, immutable exports, cleanup and refresh. These are UI checks, not live satellite evidence.
- `python3 scripts/discovery_qa.py --output qa-output/finish-20261106T023550/discovery`: partial-geography retry, distinct duplicate-city coordinates, actual nonce-CSP API request and real touch-drag/reduced-motion checks passed, no JS errors.
- `python3 scripts/live_maps.py --outside-coverage --output qa-output/finish-20261106T023550/map-provider-recovery-finished-body`: eight real checks passed, including public tiles, local features, OSM hospital popup, pan, outside-coverage failure/retry and return to covered data. No API/tile mocks, no JS/body errors.
- `python3 scripts/live_maps.py --output qa-output/finish-20261106T023550/map-readable-popup-cold-load`: final CSS/readability regression passed all five checks. `real-popup.png` was visually inspected; every visible title/tag/link is additionally tested against hit testing. AOI remains unchanged during viewport moves.
- `backend/.venv/bin/python scripts/evaluate_planner.py --output backend/validation/finish-20261106T023550/planner-final.json`: **36/36 routing, index and year checks passed** against actual local llama3.2:3b. This finite representative set is not an unrestricted language-understanding guarantee.
- `python3 scripts/live_planner_recovery.py --output qa-output/finish-20261106T023550/planner-recovery`: final new-source unsupported-question → supported optical retry/report flow, separate fresh-session evidence.

Live analysis and exports:

- `backend/.venv/bin/python scripts/live_smoke.py --output backend/validation/finish-20261106T023550/live-smoke.json`: **13/13 passed** with real local planner, CDSE search/analysis, four optical renders, historical change, radar, segmentation and upload.
- `python3 scripts/live_browser.py --maps --output qa-output/finish-20261106T023550/live-browser`: all five actual analysis/report downloads plus real map passed, no JS errors. Optical used planner navigation; change/radar/model/upload ran directly without inheriting its plan. Fresh report session is empty.
- `backend/.venv/bin/python scripts/inspect_reports.py --source qa-output/finish-20261106T023550/live-browser --output qa-output/finish-20261106T023550/report-inspection`: all five downloaded JSON files passed decoding, PNG dimensions/hashes, original timestamps/settings, plan ownership, provenance and model-fraction checks. Extracted optical imagery and model mask were visually inspected. They are real outputs, including poor experimental segmentation.

The five export filenames are `current-report.json`, `change-report.json`, `sar-report.json`, `landcover-report.json`, `uploads-report.json` in the live-browser directory. Report SHA-256 and decoded PNG SHA-256 are in `report-inspection/inspection.json`. Current route screenshots are in `browser-readable-popup`; live results and actual hospital screenshot are in their respective directories.

Fresh real journey times: optical **9.741s**, change **15.167s**, radar **3.989s**, model **4.052s**, upload **0.350s**. CDSE retrievals/render provenance are not inferred from HTTP200 alone. Latest optional ohsome history failed and was displayed honestly while satellite change remained usable. A complete 2019–2025 live annual series exists in the preceding completion evidence; do not describe the latest failed optional series as successful.

## Scientific work and artifact identity

Production ONNX is unchanged: `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`. The historic 12-location Sentinel-2 pilot (47.07% accuracy, 18.22% mean IoU, 35.29% balanced accuracy, 65.69% majority baseline) remains diagnostic only.

The frozen LandCoverNet CC-BY-4.0 experiment used 54 new regions, six continents, 24 train/12 validation/18 untouched test, minimum 231.6km separation and 4,830 hash-verified assets. Two six-band+indices candidates were trained; validation selected the linear candidate before its once-only final test. On 751,295 equivalent valid pixels:

- Candidate: **63.26% accuracy / 43.41% mean IoU / 52.32% balanced accuracy / 52.83% macro F1**.
- Original: **55.19% / 24.81% / 42.91% / 37.18%**.
- Training-majority accuracy 49.43%; RGB-centroid 30.75%.

Candidate artificial-surface IoU was 0.12%, validation rare-class support failed and the scientific qualification gates failed. Candidate accuracy 95% scene-bootstrap interval 43.02–80.40%, mean IoU 20.13–53.72%. Annual labels, resolution/mask effects, four-group mapping and unknown original checkpoint membership limit conclusions. Four classes cannot validate five original classes or individual roads/buildings. Protocol, splits, acquisition/asset hashes, candidates, selection, per-class/confusion/geographic results and exclusions are in `../completion-20261105T230416/`. No candidate was installed.

The independent SpaceNet7 CC-BY-SA-4.0 Planet RGB building-only experiment initially exposed the nodata/alpha defect. The initial eight-region outcomes are preserved as diagnostic, with a protocol-deviation record. After fixing preprocessing, a new protocol froze eight unseen regions at least 150km from all examined locations, the first lexical month, model/preprocessing hashes, support and gates before one final evaluation. On **2,045,974 valid pixels**, unchanged ONNX scored **94.19% accuracy / 48.63% mean IoU / 51.44% balanced accuracy / 51.49% macro F1**. Building IoU **3.08%**, precision32.77%, recall3.29%; 114,881 building pixels. Constant-nonbuilding accuracy94.39%, simple RGB heuristic94.50%. Rare-class support passed; scientific gates failed. Region-bootstrap accuracy interval92.08–95.83%, balanced49.93–54.14%. Median inference80.50ms, peak328.34MiB. This external building-only RGB test does not validate Sentinel-2 accuracy or compare a six-band candidate without its inputs.

Corrected protocol/results: `../continuation-20261106T010739/external-corrected/`. Used final tests were **not rerun or tuned against**. A future candidate requires a new frozen test geography and adequate rare-class evidence. Deepness code Apache-2.0 and LandCover.ai aerial data CC-BY-NC-SA-4.0 terms remain relevant; no commercial-license assurance is implied.

`artifact-verification.json` rehashes production ONNX, both candidate NPZs, regional map/source/coverage, corrected protocol/results and 65 cached SpaceNet assets. Map index SHA-256 `204feb7f365e89ef71e745495c5b7ef2abc3ed378e340a07e6357d372c4f42c4`; PBF `50799d505a75dfe17cd19d8f5138826ea0f806ae03eda652cfa0fd454889c33a`. Source is Geofabrik's immutable `western-zone-261103.osm.pbf`, OSM timestamp2026-11-03T21:24:23Z, ODbL attribution retained.

## Runtime and measured limits

Current services use frontend3000, API8004 and Ollama11434. Frontend PID28081 and API supervisor29813 are the documented launcher processes; API worker changes with source reload. Existing Ollama PID892 is untouched. Earlier pass verified clean startup/shutdown/restart and occupied-port refusal; unchanged launchers were not needlessly restarted. `running-services-final.json` records final local responses and source hashes after the last edit; fresh actual planner/browser responses exercise current source. `readiness.json` separately records actual CDSE credentials exchange, STAC200, installed local GGUF and model integrity. `/health` alone is not readiness. Existing server output pipes were not reconstructed as fictitious fresh log files; request logs, browser errors, response payloads and test traces are archived.

Controlled `benchmark.json`: warm ONNX median87.702ms/p9590.727ms (7 runs), cold172.835ms, raster177.484ms, upload175.315ms, simulated-provider change84.481ms, peak268.55MiB; standalone/API parity passed. Synthetic inputs establish speed, not accuracy. Real local map RTree queries: 44features7.44ms, 275features16.95ms, capped5001features152.21ms, processpeak65.22MiB. Query plan uses the spatial index. Regional installation originally took1247.96s and peak1697.03MiB; streaming hash improvement was tested but the entire 21-minute build was not repeated. Installed index1,629,544,448bytes, source221,937,641bytes.

The online outside-coverage request returned JSON502 after30.009s; cooldown retry returned in13.2ms (`map-runtime.json`). This demonstrates bounded failure, not restored Overpass service. Local inference is serialized/off-loop and map work bounded; these tests and cleanup checks are not proof of arbitrary sustained-load or memory-leak freedom.

## Remaining limitations and completion boundary

- **Functional local flows:** verified across all exposed modules and final connected regressions. No known actionable application defect remains from the discovery passes. This statement is bounded by the recorded tests, not a universal correctness guarantee.
- **Scientific validation:** experiments completed, qualification failed. Experimental segmentation remains visibly labelled; no reliable satellite mapping accuracy guarantee and no weight replacement.
- **External blockers:** online street details outside the installed regional coverage remain unavailable under observed public Overpass capacity/timeouts. Latest optional ohsome request also failed; satellite results and recovery remain usable. Public tiles and CDSE depend on provider/network/quota availability. A successful global live detail response is **not** claimed.
- **Deployment:** loopback local research app; single latest in-memory report, no implemented D1/R2 database, no remote publication/production readiness claim. Pattern-based DLP is not a universal private-data detector. Reports contain original user questions/settings and should be reviewed before sharing.

The unconditional whole-project gate remains limited by external provider availability and failed scientific qualification; these have not been hidden by passing build/tests or a local fallback. All independent repair, experiment and verification work described above is saved.

## Run, rollback and resume

Existing services can be used at http://localhost:3000. If stopped, from root run `npm run dev`; from `backend/` run `.venv/bin/python run.py`. Optional local Ollama serves11434 with downloaded `llama3.2:3b`. Existing credentials stay in ignored backend/.env. Choose a location; use direct optical/change/radar/model tools or ask a supported planning question; download the report before refresh. Street maps require consent; installed regional details are explicitly dated.

Rollback is per-file, using `source-manifest.json` and preserved baseline copies after reviewing newer edits. Do not reset/stash the dirty worktree or reverse a patch blindly. Production model never changed. The regional index is optional: configure another reviewed path or remove the configuration; preserve existing index/source files. Installer replacements keep `.previous-<timestamp>.sqlite` rollback artifacts. Reinstalling original dependencies should use the relevant baseline lock/requirements only after reviewing advisories. Never delete historical evaluations or reuse their final test for model selection.

Resume message: Read this report, requirements/completion-state and `../audit-20261105/RESUME.md` first. Verify ownership/readiness before starting services. Focus any future work on changed requirements, reproducible new defects or provider recovery; do not repeat completed dataset downloads, frozen final evaluations or successful expensive provider journeys without a reason. For improved segmentation, design a new precommitted satellite experiment with sufficient artificial/rare-class evidence and untouched evaluation geography.
