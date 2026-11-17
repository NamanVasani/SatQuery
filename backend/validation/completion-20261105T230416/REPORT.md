# SatQuery completion pass — 5–6 November 2026

## Outcome and completion boundary

Substantial local application repairs and an independent training/evaluation experiment are complete. **The whole requested completion gate is not satisfied.** Current nonempty Overpass detail loading and Firefox browser execution are blocked; no satellite candidate qualified, and no additional independent-dataset evaluation was completed. Do not describe this application as a reliable satellite land-cover system or production-ready service.

The requirements inventory is `inventory.json`; observable gates and final statuses are `requirements.json`. It inventories nine page files (including the legacy redirect), all API routes, application/shared UI components, libraries, model pipelines, scripts, providers and operational dependencies. Unused generated UI components receive static lint/type/build coverage; they are not falsely described as individually exercised browser actions.

## Preservation and modified scope

The pre-edit scoped baseline contains 131 nonignored source files at `qa-output/completion-20261105T230416/baseline`. `baseline.json` and `git-status-before.txt` preserve initial hashes/status. Secrets, environments, weights, datasets and historical/generated evidence were excluded from the source copy. Existing mixed changes, datasets, exports and historical audit files are preserved; no reset, stash, source-repository commit, push, remote publish, paid service or other project's process was used.

`source-manifest.json` lists only this pass's source changes against that baseline; `changes.patch` is its scoped patch. Generated evidence and the explicitly updated historical RESUME are excluded from that patch to avoid circular/generated diffs. RESUME preserves its original sections below the new dated continuation. `artifact-sha256.json` pins current reports, exports, screenshots and candidate artifacts. It excludes itself and the manifest file that pins it.

Production weights remain SHA-256 `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`. New candidates are separate NPZ files in this evidence directory; no model installer or production weights were replaced.

## Repairs and connected verification

- Local planning initially passed 21/30 routes and only 20/30 complete route/index/year cases. Deterministic capability/year grounding now constrains tool selection, rejects unsupported counts/yield/individual-object/instruction requests and unsupported comparison periods, preserves exact comparison years, and prevents fabricated years. The local model still supplies validated structured output and an allowlisted index. The same real 30-case evaluation now passes 30/30. Secret/client-identifier/contact/coordinate filtering has regression coverage; no image/upload/AOI fields are sent to fixed-loopback Ollama.
- Frontend work uses a synchronous duplicate guard, bounded per-request/whole-run timeouts and cancellation, useful cross-browser cancellation messages, cleanup and retry recovery. Completed reports retain original settings, question, area and start/completion times. Direct runs clear unrelated plans. Optional history has an explicit failure state and no longer blocks usable satellite results indefinitely.
- Reports embed the actual local PNG renders/masks for offline inspection. Optical statistics include threshold, units and valid/total pixel denominators. Source mosaic bytes and derived land-cover previews/masks have distinct hashes, and the provenance description explains which is which. Real downloaded reports were decoded and inspected; optical/change/radar PNG hashes match their raw rendering provenance. Derived model artifact hashes match their own PNG bytes.
- Map requests invalidate features on a changed area, identify source timestamps and stale same-area refreshes, use exact cache keys, share identical in-flight requests, cap response reads and retain explicit retry controls. Late cancelled responses cannot replace newer features. Popups keep escaped mapped text/source links. Consent rejection was added to browser coverage.
- Location lists load independently with a bounded timeout and retry. A failed state list no longer disables country/city selection. Duplicate city labels have distinct coordinates and cannot silently select the wrong Yulin/Suzhou/Niamey. Real touch drag, keyboard, responsive/reduced-motion and fresh-session checks passed.
- Spectral/radar rasters must match requested dimensions, WGS84 CRS and affine grid. SCL4/5/6/7 is unchanged. Missing contributing provenance fails. Sentinel-1 catalogue selection now agrees with IW dual VV/VH processing. Zero/negative power is excluded consistently from measurement and rendering; positive linear power uses 10log10. Change areas weight the actual valid gain/loss pixels by latitude, rather than assuming every geographic pixel has equal area.
- Rejected-origin, invalid-host and rate-limit paths retain security headers. Streaming multipart bytes are counted before unbounded parser spooling, including chunked bodies; file and request limits remain distinct. Raster inspection/inference run off the event loop. Block/decompression/dimension, dtype, RGB band identity and optional alpha checks precede inference. Shared inference remains serialized.
- Optional ohsome requests previously could hold an old worker during reload for minutes (five sequential 90-second calls). The full operation now has one 12-second budget, concurrent independent metrics and cancellation of unfinished calls. The backend watches only application source and has a 15-second graceful-shutdown budget. API docs now work locally with nonce CSP and no third-party scripts; mobile overflow was corrected.
- CDSE transient authentication failures recovered after a real readiness check. Authentication has at most one transport/502–504 retry with a 10-second per-attempt timeout; bad credentials and quota errors are not retried. Revoked processing tokens refresh once without replaying successful processing.

## Final regression and real integration evidence

From `backend/`:

- `.venv/bin/python -m pytest -q`: **173 passed**, 27 dependency/synthetic-raster warnings; `pytest-final.txt`.
- `.venv/bin/python test_local_port.py`: one test passed; `port-final.txt`.
- `.venv/bin/python -m pip check`: no broken requirements; `pip-final.txt`.

From project root:

- `node scripts/test_geography.mjs` and `node scripts/test_earth_texture.mjs`: passed; `geography-verified.txt`, `texture-verified.txt`.
- `npm run lint`, `./node_modules/.bin/tsc --noEmit`, `npm run build`: passed on applied frontend source; `lint-final.txt`, `typescript-final.txt`, `build-final-verified.txt`. Build-tool sourcemap/dynamic-import/Node/config warnings remain; they are not hidden test failures.
- `python3 scripts/browser_qa.py --engines chromium webkit --output qa-output/completion-20261105T230416/browser-final-corrected`: both passed. Eight direct routes, legacy redirect, history/navigation, eight desktop/tablet/mobile/landscape sizes, consent, settings retention, all analysis modes, error/retry, cancellation, exports and object URL cleanup use fixtures. These are not provider/accuracy checks. Separate Firefox launch failures are retained in `browser-summary.json` and `qa-output/completion-20261105T230416/firefox-windowed/`.
- `python3 scripts/discovery_qa.py --output qa-output/completion-20261105T230416/discovery-final-touch`: passed partial-data/retry, duplicate city, real touchscreen drag without country selection, reduced-motion mobile session, local CSP API explorer and mobile width checks.
- `backend/.venv/bin/python scripts/live_smoke.py --output backend/validation/completion-20261105T230416/live-recovered-20261106.json`: **13/13 passed**. Real installed planner, optical measurement/four renders, change, radar/radar render, satellite model and uploaded public imagery; no mocks. Raw provider sources/hashes retained. A preceding authentication-failure attempt is retained separately in `live-verified-20261106.log`; do not present that attempt as a pass.
- `python3 scripts/live_browser.py --output qa-output/completion-20261105T230416/live-browser-verified-20261106`: five real mode journeys and JSON downloads passed, no page JavaScript errors. Optical included planner-to-tool navigation; other tools executed directly. Fresh report session was empty. Complete real ohsome records were returned for 2019–2025. Reports/images are in that directory.
- `python3 scripts/verify_derived_reports.py --source qa-output/completion-20261105T230416/live-browser-verified-20261106/source.tif --output qa-output/completion-20261105T230416/derived-reports-final`: model/upload reports passed separate source/preview/mask hash checks. Subsequent `--only-uploads` checks passed after streaming and RGB-band validation; latest `qa-output/completion-20261105T230416/upload-rgb-verified/`.

Real five-mode journey seconds were optical 12.122, change 12.204, SAR 33.443, model 5.572 and upload 0.337. The final standalone upload UI check took 0.526s; the derived-provenance satellite recheck took 35.559s. Provider variability dominates these single-run values; they are not service guarantees.

The final controlled benchmark (`benchmark-final.json`) measured warm ONNX median 81.701ms/p95 82.309ms, full raster 163.873ms, upload ASGI 164.596ms, synthetic-delay change 88.356ms, peak whole-process RSS 269.53MiB. Standalone/API mask/class/hash parity passed. These are synthetic speed/integration inputs, never accuracy evidence. Current API worker RSS was about 230.6MiB; frontend compiler process about 295.1MiB in `service-resource-verified.txt`. These snapshots do not establish absence of all long-term leaks.

## Independent scientific experiment

Protocol was frozen before new labels/final outcomes; split manifest was frozen before new label inspection. LandCoverNet v1.0, 2018, CC-BY-4.0, Radiant Earth Foundation: https://source.coop/radiantearth/landcovernet (DOI 10.34911/rdnt.63fxe5). Six continents; 54 new distinct MGRS tiles: 24 train / 12 validation / 18 test. Actual minimum separation 231.6km, excluding all previously examined pilot tiles/nearby centres. All 4,830 downloaded assets were rehashed; complete six-band bundles had no duplicates across splits. Geometry/grid alignment is checked; acquisition paths, labels, consensus/SCL masks and excluded pixels are archived. There is geographic separation but no temporal holdout (all annual labels 2018). Existing checkpoint upstream training membership remains unknown.

Two candidates were trained locally with NumPy: a linear softmax and a 32-hidden-unit MLP using six Sentinel-2 bands plus NDVI/NDWI/NDBI. Only training pixels fit parameters/normalization; validation selected the linear candidate by frozen criteria. Selection/artifact hashes were written before the final-test lock. Final evaluation ran once on 18 untouched regions and 751,295 common valid pixels. Neither test outcomes nor masks were used to tune/select easier locations. Production RGB model, majority and RGB-centroid baselines use equivalent grouped labels/valid pixels; candidates legitimately use additional bands.

- Candidate: pixel accuracy 63.2637%, mean IoU 43.4085%, balanced accuracy 52.3211%, macro F1 52.8338%.
- Existing model: 55.1896%,24.8070%,42.9100%,37.1788% respectively.
- Training-majority accuracy 49.4253%; RGB nearest-centroid 30.7549%.
- Candidate IoU: other 50.9113%, artificial 0.1208%, woody 32.1139%, water 90.4879%.
- Test class pixels: other 371330/artificial 7252/woody 299131/water 73582. Validation artificial support 1544<2000; validation water appears in only one independent chip instead of two. Training support passed; test support passed; validation support failed.
- Candidate 95% independent-scene bootstrap intervals: accuracy43.02–80.40%, mean IoU20.13–53.72%, balanced accuracy29.52–62.04%, macro F1 30.23–61.50%.

**Qualification failed**: validation support, ≥70% accuracy, ≥50% mIoU, ≥60% balanced accuracy and ≥25% each-class IoU. Beating the majority/current aggregate is insufficient, particularly with artificial-surface IoU0.12%. No replacement was integrated. Separate synthetic 512×512 candidate processing median 5.33ms met the operational latency gate; performance cannot repair failed scientific validity.

`independent-protocol.json`, `manifest.json`, `selection.json`, `final-test-opened.json`, the two NPZ candidates, `independent-final.json`, `final-evaluation.log` and `data-integrity-review.json` contain per-class precision/recall/IoU/F1, confusion matrices, geographic/scene breakdowns, exclusions, source hashes and uncertainty. Raw NumPy matmul runtime warnings are preserved; all saved parameters and evaluated logits were checked finite. Their existence is disclosed, not treated as a quality guarantee. The four grouped classes cannot validate the original five classes or individual buildings/roads.

Old 12-location pilot remains diagnostic: 47.07%/18.22%/35.29%, majority 65.69%; it is not reused as a fresh final set. An additional independent DFC2020 data route was researched through primary repositories; the official DataPort page was denied by browsing policy, and an accessible appropriately licensed compatible asset was not verified. No external-dataset generalization is claimed. A future experiment needs a new preregistered population with adequate validation rare-class support and untouched new final geography. Do not tune against this final test.

## Dependencies, services and remaining blockers

Compatible Cloudflare plugin 1.67.0/Wrangler 4.158.0/Workers types 5.20261104.1 and safe transitive fixes were applied. Unused shadcn CLI dependencies were removed while preserving its exact 4.21.4 CSS and MIT notice locally. npm audit: 0 advisories (`npm-audit-final.json`). Python OSV initially found certifi/setuptools issues; certifi 2026.10.18/setuptools 84.1.0 are pinned and installed; final 46-package audit reports 0 vulnerable packages (`python-osv-final.json`). This is a dated installed-version audit, not permanent clearance.

Frontend `npm run dev` and backend `.venv/bin/python run.py` were restarted and verified at 127.0.0.1:3000/8004. Existing Ollama PID 892 remains at 11434. Current frontend PID 28081; API supervisor 29813 (worker PID can change on source reload). Startup with occupied ports failed clearly; clean API stop/restart and source-only watcher were verified. Model integrity, actual GGUF installation, CDSE authentication and complete satellite execution are distinct from `/health`. No other project's services were touched. Basic startup/readiness and port/resource records are archived.

Required external/validation gaps:

1. **Overpass real current feature journey:** primary returned 406 even on a status/tiny query; Private.coffee and documented kumi alternate timed out. Real tiles loaded, but current nonempty detail response/popups could not be established. Fixture feature/popups/cancellation/recovery pass; they do not satisfy live-provider acceptance. No mocked empty map is presented as a repair.
2. **Firefox:** default protected headless and normal windowed launches failed with macOS sandbox-extension/framebuffer/GPU errors. Harness preserves each failure and still runs WebKit. Security protections were not disabled. A supported working browser environment is needed for this engine's UI acceptance.
3. **Scientific qualification:** the experiment is complete but failed; rare-class validation/generalization and additional independent-dataset evidence remain. Current masks remain experimental. No calibrated confidence, object-count accuracy or accuracy guarantee.
4. Public CDSE/map/history providers can fail transiently; finite retries/timeouts and honest failure/recovery were tested. Local access/origin/rate/size controls are not production authentication or durable distributed operational controls. Single latest in-memory report behavior is preserved; D1/R2 placeholders do not implement a database.

## Rollback and resume

Review `changes.patch` and `source-manifest.json` first. Restore only wanted individual files from the scoped baseline, after ensuring current hashes still match this pass; do not reset/stash the entire worktree. Files newly created by this pass should only be removed when they match the manifest and are no longer required. Dependency rollback requires the paired baseline package.json/package-lock.json and a deliberate npm install; Python rollback uses baseline requirements/constraints and a recreated environment. Do not roll back just the current CA security bundle casually. Original ONNX stays in place; separate candidate artifacts can remain as evidence. Preserve historical reports/data/exports.

Resume from this report and the newest section of `backend/validation/audit-20261105/RESUME.md`. Do not repeat the old audit, re-download verified data blindly, rerun the final test, or claim completion by excluding blockers. Next work is supported real Overpass availability, protected Firefox execution, and a new scientifically qualified candidate protocol with adequate rare-class evidence. Routine functional repairs in this pass are already applied and tested.

Final verification scope: the last additions affect upload streaming/band validation and derived artifact metadata. Those paths passed subsequent real browser checks; complete satellite smoke and five-mode browser checks ran before those additive upload/metadata-only changes. The current real satellite endpoint also passed the separate derived-report check. A clean-machine dependency reinstall and long-duration production load test are not claimed.
