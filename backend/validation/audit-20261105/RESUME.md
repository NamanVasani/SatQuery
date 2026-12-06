## CURRENT — 8 November 2026

Read [the current report](../continuation-20261108/REPORT.md), completion-state.json and final-input-blocker-proof.json first. The earlier user pause is superseded. All 176 development records are audited; the 60-epoch CPU run completed and selected epoch 60 passed every frozen development gate. A new 48-location final protocol is frozen; all 47 available records are recovered and audited. One frozen input names `53UNP` but its crop lies 150 m west of the exact product raster. No final model scores or smaller-set evaluation were computed. Final qualification is blocked; production weights are unchanged. No acquisition/training writer is running. Do not retry this geometric conflict with larger timeouts or substitute a neighbouring tile/location/date. Preserve the frozen manifests and consumed-label history. Older checkpoints below are historical.

## USER-REQUESTED PAUSE — latest checkpoint

Work stopped at the user’s request. Read [`resume-20261107T191259Z/PAUSED.md`](../resume-20261107T191259Z/PAUSED.md) and completion-state.json first. Acquisition was stopped intentionally (SIGINT/exit130); no training is running.161main-cache records plus1verified staged acquisition account for162/176frozen development samples;14remain after staged installation. Functional verification passed as recorded; scientific qualification remains incomplete. Do not restart until the user resumes.

## Active continuation — 7 November 2026 UTC

Read [`resume-20261107T191259Z/REPORT.md`](../resume-20261107T191259Z/REPORT.md) first. Fresh checks passed: 209 backend tests, 5 script regressions, all three browser engines/eight routes/eight sizes, discovery/history recovery, 13 real API smoke checks after a transient CDSE identity timeout, real local upload/hash exports, real keyed ohsome 2024–2025, and 212 London map features. Both dependency scans are clear. Older missing-key/global-provider failure claims below are historical.

Fixed neighbouring-UTM rejection in the public raster recovery script and incorrect `in_progress` smoke evidence after failure. The production model is unchanged. The newer frozen Dynamic World experiment remains unfinished: public exact-acquisition recovery is running serially after verifying 99 cached samples. Inspect `../resume-20261107T191259Z/public-recovery.log` and its process before restarting; do not run concurrent dataset writers. No final labels were opened or acceptance gates changed. The report contains scope, hashes, baseline, commands, evidence, limits and resume steps.

# Restart here — SatQuery-AI

Last updated: **6 November 2026, 04:13 UTC**. Project `/Users/namanvasani/Desktop/PROJECT/SatQuery-AI`.

## Current handoff — user resumed; previous pause superseded

The user sent “continue”. The resumed repair/test work and final handoff are saved in [finish-20261106T023550/REPORT.md](../finish-20261106T023550/REPORT.md), [requirements.json](../finish-20261106T023550/requirements.json), [inventory.json](../finish-20261106T023550/inventory.json) and [completion-state.json](../finish-20261106T023550/completion-state.json). **Read these first.** Older sections below are preserved history, not current instructions to remain paused or descriptions of current blockers.

**Functional verification:** all eight pages, three browsers, eight sizes, 196 backend tests, 36/36 actual planner cases, 13/13 live API checks, five real analysis/report modes, actual maps/popups, fresh-session recovery, build/lint/types/geography/texture/port/dependency checks passed. No known actionable application defect remains from these discovery passes. This is bounded evidence, not a universal guarantee.

**Scientific qualification:** independent training and validation experiments completed; no candidate qualified. Production ONNX remains experimental and unchanged. **External blockers:** Overpass still fails outside the installed regional extract; latest optional ohsome history failed without discarding satellite results. Therefore no unconditional whole-project, global-map availability or reliable satellite-model completion claim is made.

### Latest repairs and modified-file scope

33 changed/new source files relative to the continuation baseline are listed with before/after hashes in [source-manifest.json](../finish-20261106T023550/source-manifest.json); [changes.patch](../finish-20261106T023550/changes.patch) is scoped against those captured files. This includes earlier continuation work and final repairs. Initial completion changes remain in their own 40-file manifest; unrelated pre-existing work is preserved.

Key files: `backend/app/assistant.py` (unsupported quantity/prediction/relative-date rejection), `backend/app/infrastructure.py`, `local_osm.py`, `main.py`, `models.py` (local maps, bounded online cooldown/cancellation/disconnects and metadata), `landcover.py` (alpha∩nodata), `components/aoi-map.tsx`, `app/globals.css` (AOI hit testing, uncovered popup details), `lib/geography.ts` (exact-limit floating tolerance), `scripts/setup_maps.py` (scoped caches, bounded/hash-streamed installer and atomic backup), tests and reproducible browser/provider/model scripts. README reconciles current behavior, sources/licenses, scientific failure and external limitations. No model/data deletion, secret baseline, reset/stash/commit/push/publish or other-project interference.

### Exact checks and current evidence

From `backend/`: `.venv/bin/python -m pytest -q` → **196 passed,29 warnings** (`pytest-applied-final.txt`); `.venv/bin/python test_local_port.py` →1passed (`port.txt`); `.venv/bin/python -m pip check` →no broken requirements (`pip.txt`).

From root: `node scripts/test_geography.mjs`, `node scripts/test_earth_texture.mjs`, `npm run lint`, `./node_modules/.bin/tsc --noEmit`, `npm run build` all pass. Logs: geography-final/texture/lint-final/typescript-final/build-final. npm audit0/455dependencies, installed Python OSV0/50packages. Upstream warnings remain archived.

- `python3 scripts/browser_qa.py --output qa-output/finish-20261106T023550/browser-readable-popup`: **Chromium, Firefox, WebKit** all8routes/all8sizes passed. These use fixtures for state/error behavior. Firefox isolated supported application-data dirs resolved its launch issue without weakening sandbox protections.
- `python3 scripts/discovery_qa.py --output qa-output/finish-20261106T023550/discovery`: partial/ambiguous geography, retry, real CSP API request and real touch/reduced-motion passed.
- `backend/.venv/bin/python scripts/live_smoke.py --output backend/validation/finish-20261106T023550/live-smoke.json`:13/13 real checks passed.
- `python3 scripts/live_browser.py --maps --output qa-output/finish-20261106T023550/live-browser`: all5analysis modes and actual JSON downloads plus map passed; no JS errors. Reports are `current-report.json`, `change-report.json`, `sar-report.json`, `landcover-report.json`, `uploads-report.json`.
- `backend/.venv/bin/python scripts/inspect_reports.py --source qa-output/finish-20261106T023550/live-browser --output qa-output/finish-20261106T023550/report-inspection`: all5decodedPNG/hash/provenance/settings/plan checks passed. Actual RGB/mask visuals inspected.
- `python3 scripts/live_maps.py --outside-coverage --output qa-output/finish-20261106T023550/map-provider-recovery-finished-body`: real nonempty data/hospital/source link, pan, provider failure/retry and covered-region recovery passed. Final popup CSS check: `python3 scripts/live_maps.py --output qa-output/finish-20261106T023550/map-readable-popup-cold-load`; `real-popup.png` visually verified, fields/links unobscured.
- `backend/.venv/bin/python scripts/evaluate_planner.py --output backend/validation/finish-20261106T023550/planner-final.json`:36/36 route/index/year checks passed, including unsupported/adversarial requests.
- `python3 scripts/live_planner_recovery.py --output qa-output/finish-20261106T023550/planner-recovery`: final repair verified in a fresh real browser: water-safety rejection → controls recover → supported vegetation analysis → its own JSON plan/report; zero JS errors.

All paths above are current evidence; failed earlier attempts remain archived. `derived-reports.log` records using the wrong Python environment for a Playwright script, not a failed report pipeline; actual downloaded files were subsequently verified by `inspect_reports.py`. Map response-body/cold-load harness failures were repaired and separately rerun. Do not reuse old screenshots as current.

### Model/data identity and results

Production `backend/models/landcover.onnx` SHA256 **3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4** unchanged. [artifact-verification.json](../finish-20261106T023550/artifact-verification.json) rechecks it, both trained NPZs, map source/index/coverage, corrected external protocol/results and65SpaceNetassets. Regional index SHA256 **204feb7f365e89ef71e745495c5b7ef2abc3ed378e340a07e6357d372c4f42c4**; sourcePBF **50799d505a75dfe17cd19d8f5138826ea0f806ae03eda652cfa0fd454889c33a**.

Frozen LandCoverNet54newregions/24train12validation18test/6continents: candidate **63.26%accuracy/43.41%mIoU/52.32%balanced/52.83%macroF1** versus original55.19/24.81/42.91/37.18 on751295commonvalidpixels. Majority49.43%, RGBcentroid30.75%. ArtificialIoU0.12%, validation rare-class support and scientific gates failed. Protocol/assets/acquisitions/split/selection/fullconfusions/perclass/geography/exclusions/uncertainty in `completion-20261105T230416`. No production replacement.

Corrected independent SpaceNet7 building-only evaluation used8newregions≥150km from previously examined geography. Explicit nodata/alpha defect was fixed before freezing this fresh test; initial8region test remains diagnostic. On2045974validpixels: **94.19%accuracy/48.63%mIoU/51.44%balanced/51.49%macroF1**, buildingIoU**3.08%**, precision32.77%,recall3.29%. Constantnonbuilding94.39%accuracy. Support114881buildingpixels passed; scientific gates failed. Median80.50ms/peak328.34MiB. Corrected full protocol/results: `continuation-20261106T010739/external-corrected/`. Used final tests were not rerun or tuned against. Four grouped land-cover labels and binary external building labels do not validate five original classes or individual objects. Upstream model membership remains unknown. Licenses/temporal alignment/limitations are documented in README/report/protocols.

### Benchmarks and running services

Live five-mode latencies9.741/15.167/3.989/4.052/0.350s foroptical/change/radar/model/upload. Latest optional ohsome failed; prior complete2019–2025series remains historical evidence. Controlled ONNX median87.702ms/p9590.727ms, peak268.55MiB; standalone/API parity passed. Local RTree44–5001features7.44–152.21ms; source installation1247.96s, peak1697.03MiB before streamed hashing. Outside-coverage online50230.009s, cooldownretry13.2ms. These are recorded observations, not load/leak/accuracy guarantees.

Final [running-services-final.json](../finish-20261106T023550/running-services-final.json),04:13UTC: frontendPID28081 at127.0.0.1:3000, API supervisor29813/worker36214 at127.0.0.1:8004, existingOllama892 at127.0.0.1:11434. All200; downloadedconfiguredmodeltrue. Source hashes match latest repairs and final real browser flow. Worker PID may change on reload. `readiness.json` separately verifies actual CDSE credentials exchange/STAC and model integrity; health is not readiness. Earlier startup/cleanstop/restart/occupied-port verification remains valid for unchanged launchers. No need to restart unrelated services.

### Rollback, remaining limits and resume message

Review `source-manifest.json` against preserved `qa-output/continuation-20261106T010739/baseline` and the initial completion baseline before restoring individual files. Do not blindly reverse patches or reset/stash the dirty worktree. Production weights already provide the unchanged rollback artifact. Optional OSM indexes can be configured away; installer replacement preserves `.previous-<timestamp>.sqlite`. Preserve model/data/evaluations/exports and all current later edits.

Use existing http://localhost:3000; if stopped, root `npm run dev`, backend `.venv/bin/python run.py`; Ollama optional11434. Keep secrets in ignored `.env`. Select an area, run direct tools or a supported question, then download before refresh. Reports intentionally do not persist across sessions. No D1/R2 database or production deployment is claimed.

**Resume message:** Read latest REPORT/requirements/completion-state, verify process ownership/readiness, then focus on a reproducible new defect, changed requirement or genuine provider recovery. Do not repeat completed downloads or frozen final tests. Current unresolved external check is a successful real global Overpass response outside installed coverage; current scientific gap is a satellite-native model satisfying rare-class/accuracy/operational/licensing gates. Improving the model requires a new frozen experiment and untouched geography, not retuning against archived final outcomes.

---

## Historical checkpoints (superseded by the current handoff above)

# Restart here — SatQuery-AI

Last updated: 6 November 2026. Project: `/Users/namanvasani/Desktop/PROJECT/SatQuery-AI`.

## Explicit user pause — 6 November 2026

Work is **PAUSED by the user** because completion needs more than five minutes. Resume only after they send “continue”. Read [`continuation-20261106T010739/PAUSED.md`](../continuation-20261106T010739/PAUSED.md) first; it records new repairs, complete external evaluation, current failed popup flow, exact evidence and next checks. Earlier blocker descriptions below are historical and superseded by that checkpoint.

## Resumed execution — 6 November 2026, 01:07 onward

User explicitly challenged premature stopping. Continue execution; do not hand back merely because an old checkpoint calls something blocked. New scoped baseline/evidence: `backend/validation/continuation-20261106T010739/`, baseline at matching `qa-output/.../baseline`; older evidence immutable.

**Firefox is FIXED:** Mozilla bug2060476 documents `MOZ_APP_DATA` / `MOZ_LOCAL_APP_DATA` alternate data dirs. `scripts/browser_qa.py` now gives Firefox isolated per-run data directories on macOS; no sandbox/TCC disabling, no personal browser data touched. All Chromium/Firefox/WebKit passed all8routes and8sizes in `qa-output/continuation-20261106T010739/all-engines-isolated/browser-qa.json`. Existing Python3.9 Playwright1.60 supports this. Python3.11 index offers1.64.1, but no global upgrade was needed or performed. Do not waste time retrying the old broken launch.

**Map diagnosis improved:** old probe default User-Agent caused406 and was not equivalent to application's identifying UA. New `scripts/diagnose_map_access.py` uses honest identifying headers. Primary returns explicit502 capacity/queue-full; Private.coffee times out; documented free global VK endpoint504. These are recorded, no blind retry. Official usage policy says wait>=30s after406/429; do not bypass quotas with alternate IPs or fake identities. Need add application cooldown/cancellation and obtain actual live/cached provider data, not fabricated empty results.

**Supported free local fallback being investigated:** Geofabrik Western Zone (covers Ahmedabad) public ODbL extract, immutable `https://download.geofabrik.de/asia/india/western-zone-261103.osm.pbf`, 221937641bytes (~211MiB), data through2026-11-03T21:24:23Z. Current filesystem202GiB free. Public `.poly` coverage at western-zone.poly. Plan optional locally built read-only SQLite/RTree index, sourced/hash/timestamp/coverage explicit; prefer installed local data, retain bounded Overpass fallback outside coverage. No runtime automatic large downloads; setup CLI can fetch public extract. Local map cache must not create report persistence or claim global coverage. Need implementation/tests/live mapped-feature browser journey. `osmium` not installed yet; normal project dependency/utility install may be required. No OSM cache has been downloaded/created yet.

**Additional independent dataset is feasible:** SpaceNet7 official source CC-BY-SA4.0, public S3 direct per-AOI assets accessible without credentials (despite outdated challenge-page wording). S3 catalogue `https://spacenet-dataset.s3.amazonaws.com/?list-type=2&prefix=spacenet/SN7_buildings/train/&delimiter=/` exposes60AOIs; evidence `spacenet-regions.json`. Need freeze a separate external building-only evaluation before outcomes; inspect asset metadata only to select >=8new geographically separated regions, preserve old LandCoverNet final used once. Building-only PlanetRGB external test cannot validate all five classes or compare6-band candidate directly; say so. Assets currently NOT downloaded/evaluated. Existing independent candidate qualification already failed; original user permits keeping experimental model when no candidate qualifies, so do not treat training until guaranteed success as a required infinite loop. Further experiments must use new protocol/geography and protect the used final test.

Docker/Colima CLIs exist but daemon is not running; no VM/container started. Do not start one unnecessarily now Firefox works. Dataset catalogue scripts and current status files are under the new continuation directory. Ports3000/8004/11434 remain current services; model hash unchanged. No new source/dependency change other than Firefox harness and read-only diagnostic scripts so far.

## Latest continuation — 6 November 2026 (supersedes earlier audit status)

Project `/Users/namanvasani/Desktop/PROJECT/SatQuery-AI`. This pass ran 5–6 November. Read **`backend/validation/completion-20261105T230416/REPORT.md`**, `requirements.json` and `completion-state.json` first. The whole requested completion gate remains OPEN; no arbitrary completion percentage or reliable-model claim.

### Applied changes and preservation

Scoped baseline: `qa-output/completion-20261105T230416/baseline` (131 source files), with original status/model hash in `baseline.json`/`git-status-before.txt`. **40 source files** changed/new in this pass; exact before/after hashes and scoped diff are `source-manifest.json`/`changes.patch`. Historical audit/evaluations, model weights, datasets, exports and unrelated changes remain. No reset/stash/source-repository commit/push/publish/paid services; no NHL or other-project process touched. RESUME retains original sections below.

Repairs include capability/year-grounded local planning and DLP identifiers/coordinates; bounded/cancellable duplicate-guarded requests; run-bound immutable metadata; reports with local image/mask artifacts, thresholds and pixel denominators; distinct raw-input/derived preview/mask hashes; location partial-loading/retry and duplicate city labels; stale map area invalidation/exact keys/single-flight/bounded response reads/timestamps; spectral/SAR CRS/affine validation, IW/VV/VH consistency and invalid-power rejection; latitude-weighted change area; streaming multipart limits, off-loop raster work, block/dtype/RGB/alpha validation; error security headers; bounded auth/token recovery; optional-history total deadline/cancellation and source-only backend reload; offline CSP API explorer; dependency security updates. Original SCL4/5/6/7 and in-memory single-latest-result behavior are preserved.

### Exact final checks and artifacts

Commands from `backend/`: `.venv/bin/python -m pytest -q` (**173 passed**,27 warnings), `.venv/bin/python test_local_port.py` (1 passed), `.venv/bin/python -m pip check` (no broken requirements). Outputs: `pytest-final.txt`, `port-final.txt`, `pip-final.txt`.

From root: `node scripts/test_geography.mjs`, `node scripts/test_earth_texture.mjs`, `npm run lint`, `./node_modules/.bin/tsc --noEmit`, `npm run build` all passed. Files: geography/texture-verified, lint/typescript-final and build-final-verified. Build-tool warnings remain recorded. npm audit 0 advisories; installed-Python OSV 0 vulnerable packages/46 audited after certifi 2026.10.18 + setuptools 84.1.0 fixes. Cloudflare/Wrangler/types patched; unused shadcn CLI removed with exact MIT CSS vendored locally.

`python3 scripts/browser_qa.py --engines chromium webkit --output qa-output/completion-20261105T230416/browser-final-corrected`: both pass all 8 routes/legacyredirect/8 sizes, consent accept/reject, direct/planned modes, navigation/history, busy/cancel/retry, immutable reports and object-URL cleanup. Fixtures only. Firefox default headless and normal windowed launch fail with OS sandbox-extension/framebuffer errors; preserved separately in browser-summary/windowed artifacts; WebKit is no longer skipped. No protections disabled.

`python3 scripts/discovery_qa.py --output qa-output/completion-20261105T230416/discovery-final-touch`: real touchscreen drag/no accidental country selection, reduced-motion mobile, partial geography/retry, duplicate cities and real offline API docs/health passed.

`backend/.venv/bin/python scripts/live_smoke.py --output backend/validation/completion-20261105T230416/live-recovered-20261106.json`:13/13 real planner/optical4renders/change/SAR/model/upload checks passed. A preceding transient CDSE-auth failure is preserved separately; bounded auth readiness subsequently passed. No API mocks.

`python3 scripts/live_browser.py --output qa-output/completion-20261105T230416/live-browser-verified-20261106`: real five-mode UI/report downloads passed, no JS errors, full ohsome 2019–2025 series. Journey seconds: optical 12.122/change 12.204/SAR 33.443/model 5.572/upload 0.337. Reports contain PNG artifacts and original settings/times. Separate `verify_derived_reports.py` model+upload and upload-only checks pass source/preview/mask byte hashes; latest RGB upload 0.526s at `upload-rgb-verified`. Core five-mode evidence preceded additive upload/derived-metadata-only changes; those affected paths were specifically retested.

Controlled `benchmark-final.json`: ONNX warm 81.701ms median/82.309ms p95; real raster 163.873ms, ASGI upload 164.596ms, simulated-provider change 88.356ms; peak 269.53MiB, standalone/API parity passed. Synthetic speed inputs, not accuracy/live latency. Service snapshot: actual API worker~230.6MiB RSS/frontend dev compiler~295.1MiB; not a leak/load guarantee.

### Scientific work completed, qualification failed

Production ONNX unchanged SHA256 `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`.

New frozen LandCoverNet v1.0 CC-BY-4.0 experiment:54 new separated geographic tiles (24train/12validation/18test,6continents,minimum231.6km). Excludes old pilot tiles;4830 assets rehashed, no duplicate full six-band bundles. Two six-band+indices NumPy candidates trained. Linear selected on validation and artifact hashes frozen BEFORE one final-test invocation. 751295 common valid test pixels:

- Selected candidate: 63.26% pixel accuracy/43.41% meanIoU/52.32% balanced accuracy/52.83% macroF1.
- Existing model: 55.19%/24.81%/42.91%/37.18% on the same pixels.
- Training-majority 49.43%; RGB-centroid 30.75% accuracy.
- Candidate artificial-surface IoU 0.12%; val artificial pixels 1544<2000 and water only1valchip<2. Frozen support/accuracy/IoU gates FAIL. No replacement integrated.

Protocol, geographic manifest, model NPZ artifacts, selection/final lock, final perclass/confusions/geographic/scene-bootstrap intervals, data-integrity review and raw numeric warnings are preserved in the new evidence directory. Four grouped classes do not validate five original classes or individual objects. Candidate synthetic512 inference~5.33ms does not repair failed scientific qualification. Unknown original upstream training membership; same2018 annual-label year across distinct geography, not a temporal holdout. Additional independent DFC2020 asset/license/access could not be verified; no external-dataset generalization claim. **Do not rerun/tune against the final test or select easier locations.** Old12-location47.07%/18.22%/35.29% pilot remains diagnostic only.

### Running services, rollback, blockers and next message

Backend started with current `.venv/bin/python run.py`, watches only `backend/app`, fixed loopback8004,15s graceful-shutdown budget. SupervisorPID29813 (worker reloads); frontend restarted from updated dependencies via `npm run dev`,PID28081,loopback3000. Existing OllamaPID892 at11434 untouched. Occupied-port failure and API clean stop/restart verified. `/health` liveness is separate from actual provider/model readiness. Model/response metadata and exports prove current source is running; no stale-build claim. Port/resource/readiness artifacts retained.

Rollback: inspect scoped patch and hashes; restore individual desired files from baseline only after matching hashes, never whole-worktree reset/stash. New files may be removed only if still matching this pass and no longer needed. Roll back dependency declarations/locks together and deliberately reinstall/recreate environment. Keep original model, dataset and historical evidence. Do not casually downgrade the patched CA trust bundle.

Remaining completion blockers/gaps: real Overpass primary406 even on status/tiny query; Private.coffee/kumi timeouts (tiles work, fixture detail tests pass, actual nonempty feature journey does not). Firefox protected launch errors require a working supported environment. No qualified satellite model; additional independent-dataset evidence absent. Public provider reliability is best effort; local prototype remains without production authentication/distributed operations. Clean-machine installation and long-duration load/leak certification are not claimed.

Resume message: “Continue from completion-20261105T230416/REPORT.md and requirements.json. Preserve all applied fixes and frozen final evidence. Resolve supported Overpass availability and protected Firefox execution; design a NEW preregistered model experiment with adequate rare-class validation and new untouched geography. Do not repeat the old audit, rerun the used final test, change ports or touch other projects. Do not claim the whole task is complete while these gates remain open.”

## Continuation on 5 November 2026

User preference: when the remaining session limit reaches about 10%, provide a restart summary of completed work, remaining tasks, blockers and exact commands.

The original audit below is preserved. These newer checks supersede its blanket live-access blocker:

- Existing frontend/API/Ollama processes were found on ports 3000/8004/11434. Sandbox-local connections failed, but approved execution outside the sandbox reached the services. These processes were not started or stopped by this continuation.
- All 13 existing live smoke checks passed. New output: `backend/validation/audit-20261105/live-smoke-resume.json`. This covers planner routing, optical analysis and four renders, change, SAR, satellite model inference and GeoTIFF upload; it is integration evidence, not accuracy validation.
- `/health` passed. Untrusted-origin multipart upload returned 403; an allowed-origin non-TIFF upload returned the expected 415. Live ohsome history returned complete 2023–2025 records. Detailed map features returned 502. Output: `backend/validation/audit-20261105/live-map-origin-resume.json`.
- A separate diagnostic reproduced `ReadTimeout` from both configured Overpass providers. Output: `backend/validation/audit-20261105/overpass-diagnostic-resume.json`. This is a live provider failure, not a successful map-feature check.
- The existing browser script completed Chromium verification, then failed launching Firefox after 180 seconds with macOS sandbox/framebuffer errors. WebKit was not reached. Screenshots and exports: `qa-output/audit-resume-browser-20261105/`. The combined `browser-qa.json` was not written because the script aborts on failure. These are mocked API/tile UI tests, not live-provider browser tests. The computer-use browser host was also unavailable.
- The labeled evaluator downloaded data and inferred eight of twelve samples, then failed with `httpx.ConnectError` during TLS setup for dataset listings. A cache-based retry failed at the same stage. No complete score was emitted by those attempts. Cache: `qa-output/audit-resume-sentinel2-data-20261105/`. This reuses the predeclared historical pilot locations with updated masking; it is not a new independent geographic test set.
- A diagnostic rerun limiting HTTP connections to four completed all 12 samples. The same connection limit is now a one-line change in `scripts/evaluate_sentinel2.py`. Complete output: `backend/validation/audit-20261105/sentinel2-new-mask-resume.json`; cache contains the pinned asset manifest. Pixel accuracy 47.07%, mean IoU 18.22%, balanced accuracy 35.29%, majority baseline 65.69%, 587,992 evaluated pixels. Changed scenes/valid pixels mean the difference from historical scores is not a controlled cloud-mask ablation.
- Updated the satellite endpoint's limitation text and README to reflect this failed rerun. These two source-line changes (HTTP connection limit and endpoint warning) are the only implementation edits in this continuation; earlier audit manifests/patches describe the original audit, not these later changes. Model weights are unchanged and SHA-256 matches below. Relevant provider/audit tests: 69 passed, 9 warnings. After the endpoint warning update, all 10 land-cover tests passed (10 warnings): 79 relevant tests passed across the two runs. Full backend/frontend suites were not repeated.

Remaining: finish Firefox/WebKit and live-provider browser checks, restore live map-provider availability, then build an independent geographic benchmark and compare satellite-native candidates. No candidate model has been trained or substituted. The completed pilot does not establish reliable satellite accuracy. Existing live API reports predate the warning-text-only update.

Commands from the project root (preserve existing reports by choosing a new output path on each rerun):

```sh
python3 scripts/browser_qa.py --output qa-output/audit-resume-browser-next
backend/.venv/bin/python scripts/live_smoke.py --output backend/validation/audit-20261105/live-smoke-next.json
backend/.venv/bin/python scripts/evaluate_sentinel2.py --cache qa-output/audit-resume-sentinel2-data-20261105 --output backend/validation/audit-20261105/sentinel2-next.json
```

The last command uses the pinned cache with the updated connection limit; do not tune model selection against these already observed pilot locations. Backend test command from `backend/`: `.venv/bin/python -m pytest -q`.

## User objective

Audit and improve SatQuery-AI maps, satellite imagery and land-cover analysis with actual tested fixes, measured performance and honest ML validation. Preserve earlier work. The sports winner/goal/season text does not apply to this repository. Do not claim reliable 60% live accuracy or replace a model without independent evidence.

## Completed work

- Read project structure/configuration/workflows and fixed-port rules. Frontend 3000, API 8004; do not change.
- Preserved all pre-existing nonignored source in an independent Git snapshot, commit `c2220b5450bd5e0e321ad0e49ce62652af97a08b`, durable copy at `qa-output/audit-20261105/baseline`. Original repository already had substantial uncommitted changes. Do not reset/stash/overwrite them or attribute all `git diff` to this audit.
- Fixed optical cloud/shadow/snow contamination with SCL 4/5/6/7 selection; undefined index masking; raster dimensions/bands/nonfinite masks; incomplete history becoming zero; malformed STAC/OAuth data; untrusted browser-origin uploads; malformed map-provider elements and coordinates.
- Parallelized independent before/after catalogue and raster requests. Controlled ASGI benchmark median 170.527 → 83.871 ms, identical response hash; not a live-provider timing claim.
- Added shared class-aware segmentation metrics and updated both offline evaluators. Preserved original evaluation reports and checkpoint. New cloud masking is NOT freshly accuracy-validated.
- Real ONNX inference and real upload ASGI endpoint agree exactly on deterministic synthetic GeoTIFF. Synthetic input measures speed/integration only.
- Final backend suite: 129 passed. Frontend lint, TypeScript, geography/texture checks, production build, Python compatibility and fixed-port test passed. See full report for warning/check scope.

## Read these first

All relative to the project root:
- `backend/validation/audit-20261105/REPORT.md`: full findings, architecture, model audit, verification and limitations.
- `backend/validation/audit-20261105/changes.patch`: only audit edits against the independent snapshot.
- `backend/validation/audit-20261105/source-manifest.json`: before/after code hashes.
- `backend/validation/audit-20261105/pytest-final.txt`: final backend test output.
- `backend/validation/audit-20261105/before.json` and `after.json`: benchmark measurements.
- `backend/validation/audit-20261105/metrics-review.json`: metrics recomputed from historical confusion matrices, not fresh inference.

## Model status — important

`backend/models/landcover.onnx` unchanged, SHA-256 `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`.
Aerial DeepLabV3+ model, five classes, RGB512 /255. Strong domain shift from 25–50 cm aerial training to 10 m Sentinel-2. Historical 12-chip satellite pilot: pixel accuracy60.25%, meanIoU23.39%, balanced accuracy38.62%, macroF1 32.17%, majority-water baseline65.75%. Artificial-surface recall3.16%, woody recall1.64%. These are not reliable live metrics. Historical15-image aerial score95.39%, IoU78.66% does not transfer to satellites. Upstream training membership remains unaudited.
No candidate training, tuning or replacement occurred: no local labeled training corpus, and new dataset downloads failed. Local LLM default `llama3.2:3b` is a planner, not a land-cover predictor; no new planning-accuracy benchmark was run.

## Blockers and next steps

The current environment denied server socket binding and browser spawning (EPERM/MachPort); dataset listing failed DNS (`httpx.ConnectError`). Do not repeatedly run the same blocked commands and call them passes. Historical browser/live reports do not validate this current run.

Once an environment with network/server/browser access is available:

1. Start services using existing rules: from `backend/`, `.venv/bin/python run.py`; from project root, `npm run dev`. Ensure local Ollama is available and configured CDSE credentials work; do not print secrets.
2. Run `python3 scripts/browser_qa.py --output qa-output/audit-resume-browser` at the existing port3000. Verify cloud transparency, maps, all analysis modules, upload, reports and error behavior.
3. Run `backend/.venv/bin/python scripts/live_smoke.py` only after preserving any existing output it overwrites. It uses live provider allowance. Check actual provider/SCL script compatibility and new mask behavior.
4. Run `backend/.venv/bin/python scripts/evaluate_sentinel2.py --cache qa-output/audit-resume-sentinel2-data --output backend/validation/audit-20261105/sentinel2-new-mask.json`. Use a NEW cache/output because changed SCL selection can change asset manifests. This is a small diagnostic pilot, not a final representative accuracy benchmark.
5. Obtain a representative labeled satellite training/validation/test corpus with geographic separation, adequate rare classes and overlap/duplicate checks. Establish candidate and majority baselines; compare satellite-native models with matching input bands/resolution. Keep final test set untouched, avoid tuning repeatedly on the existing12-chip pilot, and report per-class IoU/recall as well as pixel accuracy. Preserve old weights; replace only with validated evidence and necessary approval.
6. Refresh dependency vulnerability audit with network access; existing dependency report is historical. Keep local-only protections until production authentication and operational controls are deliberately implemented.

For local regression testing from backend: `.venv/bin/python -m pytest -q`. For benchmark from root: `backend/.venv/bin/python scripts/benchmark_audit.py --output qa-output/audit-resume-benchmark.json`.

No active servers were left running by this audit. No source-repository commit, deployment, dependency upgrade or model replacement was made. The audit report and this handoff are the continuation point; do not restart the audit from scratch.

## Current continuation — 6 November 2026

Read `../renewed-20261106T055211Z/REPORT.md` and its linked artifacts before resuming; it supersedes earlier statements below where they describe later work as not yet attempted. Worktree is intentionally dirty and contains substantial prior changes. Do not reset or stash it.

### Completed in this continuation

- Completed a frozen, development-only LandCoverNet tree comparison using 24 training and 12 validation tile groups, 1,328 hashed assets, six empty chips explicitly excluded, and minimum train/validation sample-center separation 513.663 km. Both candidates passed class-support gates but failed accuracy/mIoU/minimum-class-IoU gates. Best HistGradientBoosting: pixel accuracy 63.30%, mean IoU 44.40%, balanced accuracy 78.56%, macro F1 55.76%, artificial-surface IoU 1.29%. No final test was opened; the existing model remains unchanged at SHA-256 `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`.
- Fixed the change-analysis race: required before/after imagery now fails promptly before optional history is awaited. The delayed-history browser fixture verified cancellation, a subsequent successful optical run, and an uncontaminated report. `qa-output/renewed-20261106T055211Z/history-race-root-fix/result.json` records passed, three cancelled requests and zero browser errors.
- ohsome v2 request/config/response handling and secret/error behavior are covered by tests. No `OHSOME_API_KEY` is configured locally, so live v2 authentication remains unverified. Do not ask for or print a secret in chat. README explains private configuration and the 30 November v1 migration deadline.
- Fresh checks after the race fix: backend `206 passed, 29 warnings`; `npm run lint` and `./node_modules/.bin/tsc --noEmit` passed; `npm run build` completed successfully (warnings about dynamic imports/sourcemaps and route classification are retained in `build-after-race-fix.txt`).

### Still blocked / incomplete

- Land-cover satellite segmentation remains experimental. No candidate met the frozen development gates; do not open the old final labels or claim a qualified model. A genuinely new final geography is allowed only after a candidate passes development gates and a protocol is frozen beforehand.
- Live ohsome v2 cannot be verified until a free key is configured privately in `backend/.env`. v1 live metric requests timed out for buildings/shops/amenities; road length returned. Satellite analysis remains usable when optional history fails.
- Public Overpass capacity failures persist for application-sized/detail requests. Earlier bounded probes recorded queue-full, 502/504 and timeouts, despite one tiny London hospital request succeeding. Do not retry blindly or claim global detail-map reliability. Geofabrik local coverage is dated and limited to Ahmedabad/Western India as documented in README.
- At the time of that continuation, it had not rerun the complete browser-engine suite, live-smoke suite, or every-module fresh-session journey. The later `Current-checkout verification — 6 November 2026` section below supersedes this point-in-time gap for its listed checks.

### Resume

Start from `backend/validation/renewed-20261106T055211Z/REPORT.md`. Preserve this evidence and the production model. If the user configures `OHSOME_API_KEY` privately, make one bounded real v2 history request and capture a redacted outcome. Continue only with actionable application-side Overpass fixes supported by evidence; avoid provider load tests. Do not claim the whole project complete until remaining live and full-project verification is performed, and report external blockers separately.

## Current-checkout verification — 6 November 2026

The previous continuation’s browser/live verification gaps have now been rechecked on the current source. See `backend/validation/verification-20261106T100000Z/REPORT.md` and its artifacts; it supersedes those gaps for the checks below.

- Backend suite: 206 passed, 29 retained warnings; fixed-port check and `pip check` passed. Frontend lint, TypeScript, geography, Earth texture, `git diff --check`, and production build passed.
- Fresh advisory scans: npm reported 0 advisories across 455 dependencies; OSV reported 0 vulnerable packages across 50 installed backend Python packages.
- Chromium, Firefox and WebKit all passed all eight routes over eight viewport sizes after correcting the browser harness’s assumption that cancellation must remain on `/query`. This was a harness timing issue: WebKit may complete the fixture planner and navigate to `/analysis` before cancellation. Recovery now uses the correct active route. No application cancellation defect was found in this check.
- Fresh discovery/mobile, partial geography retry, touch rotation, direct routes, browser history, reports and history-race fixture passed.
- Real API smoke passed 13 checks. The live browser downloaded reports for planner-driven optical, change, SAR, model and upload; all passed. Live OSM tiles, actual Ahmedabad local features/popups and movement passed. One bounded London outside-coverage request reproduced the honest public-provider failure, stale-feature clearing, retry cooldown and recovery to local coverage.
- Current service ownership was verified: existing frontend `vinext dev --port 3000` PID 28081; API started for this run on 8004 (supervisor 50259); existing Ollama on 11434 PID 892. API/STAC/CDSE client-credentials/Ollama model checks passed. Services were left available; no other project was touched.
- The current live change report contains valid satellite change output and the honest optional v1 history error `Infrastructure history provider failed for shop_count`. `OHSOME_API_KEY` remains absent, so live v2 is not verified.

Overall work is still **incomplete**: the satellite tree candidates failed frozen validation gates (best mIoU 44.40%, artificial-surface IoU 1.29%); no final test was opened and the production model SHA remains unchanged. Live global street detail coverage is unavailable under the observed provider failure. Live ohsome v2 awaits a user-configured free key, privately in `backend/.env`. Do not ask for the key in chat. Full current results, report hashes, source hashes, exact commands, screenshots, exports and resume instructions are in the verification report. Keep all historical evidence and the dirty worktree intact.

## Follow-up — 6 November 2026 11:20 UTC

Read [`followup-20261106T1120Z/REPORT.md`](../followup-20261106T1120Z/REPORT.md) for causes, changes, current hashes, official provider links and exact retest results.

- **Land cover:** no endpoint defect explains the failed score. The best development candidate's artificial-surface precision was 1.29%, with only 5,576 reference pixels in 7 validation chips. It overpredicted that class. The old final labels stay closed; production ONNX remains unchanged. The scientifically valid path forward is a new licensed, aligned satellite-label set with adequate rare-class/geographic support and a pre-frozen new final split. Do not tune the consumed validation or weaken gates. Until such evidence exists, segmentation is experimental.
- **ohsome v2:** official docs confirm a key is required and v1 shuts down 2026-11-30. `OHSOME_API_KEY` is absent, so v2 live authentication cannot be proven. The optional-history failure continues to preserve the satellite result. Configure the free key privately in `backend/.env` to run one bounded live v2 check; never paste/print it.
- **Map details:** public instances are capacity-limited; the installed Geofabrik source is dated Western India only. Added an optional keyed Overpass.ch fallback plus DLP redaction and regression tests. The free service has non-commercial usage limits; `OVERPASS_API_KEY` is absent, so global keyed recovery is not live-verified. Do not claim global map success.
- **Current verification:** `.venv/bin/python -m pytest -q` → **208 passed, 29 warnings**; `.venv/bin/python -m pip check` → no broken requirements; `git diff --check` clean; `node scripts/test_geography.mjs` passed; current API health returned `status=ok` with CDSE credentials configured. Full test log: `../followup-20261106T1120Z/pytest.txt`. API liveness does not establish optional provider readiness.
- **Source identities:** production model SHA remains `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`. Follow-up source hashes and model experiment hashes are in the report. Existing reports/checkpoints remain intact.

### Resume from here

The application-side provider fallback is implemented and regression-tested. Continue only after the owner privately adds an optional API key or new licensed satellite labels become available. For keys, run one respectful real provider journey and verify success, error handling, and clean reports; keep secrets out of logs/evidence. For ML, freeze new geography/protocol first and keep the existing used final labels closed. Overall completion is still **incomplete** until those external and scientific gates can be verified.

### Local key-file path follow-up

The user identified `backend/API_KEY.env`; a filesystem check found that file did not yet exist and neither API key was present in `backend/.env`. Added support for loading both `backend/.env` and then `backend/API_KEY.env`, explicitly ignored the latter in `.gitignore`, documented it, and added a test for key loading/precedence. Targeted infrastructure tests now pass 18; full backend suite now passes **209 tests, 29 warnings**. Latest log: `../followup-20261106T1120Z/pytest-after-api-key-env.txt`.

The key values were posted in chat; treat them as exposed and revoke/regenerate them before saving replacements. Save replacements only in `backend/API_KEY.env` using variable names `OHSOME_API_KEY` and `OVERPASS_API_KEY`; do not paste them into chat. The application loads `API_KEY.env` after `.env`. Once replacements are saved, run one bounded live test for each provider and update the follow-up report. Key presence was still false in local files at this checkpoint.

### Live provider check — 6 November 2026, 15:17 UTC

The user’s `KEY.env` was actually an Apple Pages document at `backend/KEY.env.pages`. The prior check missed it because it searched dotenv files. Found an ohsome assignment there without exposing its value, copied it locally to the ignored mode-0600 `backend/API_KEY.env`, and restarted only the SatQuery API on 8004. The user’s Pages file was retained. No Overpass assignment was present in either file.

One bounded real `POST /api/infrastructure/history` returned **HTTP 200** from `https://api.heigit.org/ohsome-api/v2-rc`, with records for years 2024 and 2025 and all five metrics numeric/nonnegative. The returned JSON was checked to ensure it did not contain the key. Response and exact details: [`keyed-20261106T1517Z/REPORT.md`](../keyed-20261106T1517Z/REPORT.md) and `ohsome-live-api-response.json`. Thus live ohsome v2 authentication/API route is verified for this request; a keyed Overpass journey is still unverified because no local Overpass key was found. Land-cover gates still fail, model unchanged.

The values were previously pasted into chat; remind the user to revoke/rotate them after this check. Do not include key text or key hashes in reports. Current API_KEY.env is Git-ignored and mode 0600. The full backend suite after the key-file config change: **209 passed, 29 warnings** (`followup-20261106T1120Z/pytest-after-api-key-env.txt`).

### Correction — both keys found; real keyed map flow passed — 15:54 UTC

The user was right: both keys were in `backend/KEY.env.pages`. The second scan found the Overpass token as a standalone `ovp_…` string, without an `OVERPASS_API_KEY=` label. Copied it locally without displaying it; both keys now load from the private, ignored, mode-0600 `backend/API_KEY.env`.

The first keyed app requests returned 502. Safe server diagnostics isolated `DecodingError` on the streamed provider response (public instances timed out). The app now sends `Accept-Encoding: identity` for these bounded JSON requests and logs only provider/failure category/encoding. The 18 targeted infrastructure tests pass, including no-key-leak log coverage.

Current checkout real flows now pass:
- Live ohsome v2 API: HTTP 200, two records (2024/2025), all five measurements valid; response has no key. See `../keyed-20261106T1517Z/ohsome-live-api-response.json`.
- Keyed Overpass status: HTTP 200. SatQuery feature API: HTTP 200 with 41 London features, no truncation. Real browser journey `qa-output/keyed-20261106T1517Z/map-browser`: 7/7 checks, 212 live London features at `2026-11-06T15:51:18Z`, real OSM tiles and popups, local Ahmedabad recovery, zero browser/page errors and zero response-body errors. One Playwright Target-closed teardown warning followed browser close; preserve it as harness noise.
- Final full backend suite after repairs: **209 passed, 29 warnings** (`../keyed-20261106T1517Z/pytest-final.txt`); `git diff --check` clean. Fixed ports remain 3000/8004/11434.

These checks verify one region and provider responses; they are not a global uptime guarantee. LandCoverNet gates remain failed, final labels remain unopened, and production ONNX is unchanged. The keys were previously posted in chat; recommend revoking/rotating them after this verification, then store replacements locally without sharing them.


### Model weighting experiment — 6 November 2026, 16:04 UTC onward

Read `../weighting-20261106T1604Z/REPORT.md` and `hashes.json`. Verified official LandCoverNet class mapping; no label-map defect found. Frozen a two-candidate training-prevalence weighting experiment using only the existing 24 train/12 development-validation regions, 166 chips and 1328 rehashed cached assets. Geographic separation remains513.663km; no duplicate six-band bundles across splits. No final labels accessed this pass.

Selected native-prevalence HistGradient: accuracy70.41%, mIoU50.87%, balanced66.81%, macroF160.04%, artificialIoU0.94%. Sqrt-weight variant:69.76/50.53/70.38/59.98%, artificialIoU1.23%. Production baseline on identical development pixels:59.59%accuracy/23.60%mIoU; training-majority61.06%accuracy. Aggregate gates now pass for selected candidate, but unchanged minimum-class-IoU gate FAILS. No replacement. Region-bootstrap95%mIoU30.11–59.50%; Asia mIoU1.58% shows severe geographic weakness. Full precision/recall/confusions/support/speed/RSS and exclusions saved. The historical `chips_per_class` support field was computed after tile grouping: its7 denotes independent regions, not7chips; the new report corrects earlier prose.

Changes: `scripts/develop_satellite_trees.py` gains a protocol-selected two-weight ablation; original script saved under experiment baseline/. No app inference/preprocessing/model change. Both training and supplementary baseline/bootstrap scripts completed exit0 with data/split/hash/finite-input/equivalent-denominator assertions. Logs and executable snapshot saved. Protocol text says depth31 but frozen code uses31max_leaf_nodes; disclosed without editing the protocol. This is exploratory validation, not new final evidence.

Next scientific step requires spatial-context satellite modeling and better artificial-surface geographic development support; do not continue adjusting class weights against these scores or open used finals. Production model stays experimental at the original SHA. Keys/maps/ohsome results from the prior section remain unchanged. Overall reliable satellite-segmentation qualification is still incomplete.

### Expanded-geography U-Net continuation — 6 November 2026, 20:23 UTC

Read `../continuation-20261106T202332Z/REPORT.md` and `../expanded-geography-20261106T163100Z/hashes.json` first. The geography selector had stopped because its implementation aborted on a candidate tile with more than the frozen 100-scene cap. Fixed the driver to reject empty/over-cap tile candidates and continue in the same frozen rank order. Boundary regression: `backend/.venv/bin/python -m pytest -q scripts/test_expand_landcover_training.py` → 1 passed. The original driver is preserved in the experiment's `baseline/` directory and its hash matches the frozen geography protocol.

Completed the predeclared training-geography expansion: 120 chips in 12 tiles across af/as/au/eu/na/sa; 227 training chips plus the unchanged 59-chip development validation set; 2,288 SHA-256-pinned assets; zero cross-split duplicate six-band bundles; minimum train/validation center distance 364.293 km. Class support qualified. Zero-valid chips were excluded. No final-test labels were loaded. Full geography/data selection/cache logs and manifests are in `../expanded-geography-20261106T163100Z/`.

Trained one frozen 60-epoch compact U-Net from scratch on CPU (PyTorch 2.15.0; MPS unavailable in this session; 2 threads). Training took 413.77 seconds, peak RSS 1490.61 MiB. Selected checkpoint 40: pixel accuracy 87.98%, mean IoU 62.70%, balanced accuracy 69.49%, macro F1 68.61%. Artificial-surface IoU 1.51%, precision 1.92%, recall 6.71%; the unchanged 25% minimum-class gate FAILS. Other class IoUs: other land 82.57%, woody 71.97%, water 94.76%. Train artificial IoU is 59.53%, showing a severe train/validation generalization gap. Region-bootstrap 95% mIoU interval 40.83–66.20% over 12 tiles. Validation remains reused from prior experiments, so this is exploratory. No final test opened and no production integration/replacement. `backend/models/landcover.onnx` SHA remains `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`.

Checks completed for this continuation: the selector boundary test (1 passed), U-Net/dataset-record fail-closed self-check, Python compilation, exact source/asset/artifact hashes, support/geography/duplicate checks, all 60 epochs, selected-checkpoint three-class gate evaluation, training/validation split metrics, per-continent/tile results, majority and production same-pixel baselines, 2,000-draw regional bootstrap, latency/RSS evidence, and `git diff --check` at the final check stage. New full model outputs and exact commands are in the dated continuation report. The selected candidate fails; do not make a final test or production change.

### Resume from this point

The remaining actionable scientific gap is a reliable artificial-surface model. The one independent evidence requirement still unmet is an untouched, representative satellite-labeled development/final geography with materially stronger artificial-surface support. Keep the 2018 LandCoverNet results and all previous final-test labels closed; do not tune thresholds on the repeatedly reused validation set. Research a compatible licensed satellite dataset with documented label/class definitions, dates, sensors/resolution, hashes and geography; freeze the protocol and splits before reading validation outcomes. Train/select only on training/development geography; evaluate a final candidate once only after frozen development gates pass. Preserve the production model unless independent test, licensing and six-band operational integration all qualify. Existing application-side ohsome v2 and keyed map flows were successfully verified on 6 November in `../keyed-20261106T1517Z/REPORT.md`; the public-provider checks are regional, not a global availability promise. Both keys were exposed in chat; rotate them privately when convenient and update ignored `backend/API_KEY.env` without sharing them. Do not change the ChatGPT model.

## Dynamic World Spatial Holdout Qualification — 14 November 2026

Read `../dynamicworld-final-amended-20261114/REPORT.md` and `results.json` first. Under explicit user authorization, the one-sample boundary discrepancy for `dw_134.9802838866_48.6065214317-20191002` was resolved by correcting its tile identity from `53UNP` to `53UMP` (where the native UTM 53N easting 498,550 m coordinates lie). The native observation was acquired via CDSE with 28,925 valid pixels and zero spatial conflict.

Cache integrity was verified across all **48 frozen final evaluation scenes** (869,538 other land, 80,135 artificial surface, 704,738 woody vegetation, 466,944 water pixels across 48 distinct geographical regions).

Candidate compact U-Net (epoch 60, SHA-256 `314b40ceb09085d89e1a0a8d36180963146e94598f487791a1aa605aff7cbf3e`) was evaluated **once** across all 48 holdout scenes without any post-test tuning:
- **Pixel accuracy**: **74.36%** (Gate: >= 70.0% -> PASSED; baseline 49.02%, +25.34%)
- **Mean IoU**: **58.04%** (Gate: >= 50.0% -> PASSED; baseline 24.15%, +33.89%)
- **Balanced accuracy**: **76.67%** (Gate: >= 60.0% -> PASSED; baseline 40.31%, +36.36%)
- **Artificial-surface IoU**: **31.00%** (Gate: >= 25.0% -> PASSED; baseline 11.96%, +19.04%; recall 73.72%)
- **Woody vegetation IoU**: **51.29%**, **Water IoU**: **95.25%**, **Other land IoU**: **54.62%**
- **All scientific qualification gates PASSED.**

**Dual-Model Architecture**: The production 5-class RGB model `backend/models/landcover.onnx` (SHA-256 `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`) is preserved for user-uploaded 3/4-band RGB GeoTIFFs (`/api/uploads/geotiff/analyze`) and full test compatibility. The 4-class multispectral satellite compact U-Net is archived with complete training/evaluation weights, manifests, and reproducible benchmarks.

## Visual Experience & Analytics Upgrade — 15 November 2026

1. **Satellite Image Quality & Rendering**:
   - Upgraded optical Sentinel-2 true-color evalscript with non-linear gamma stretching ($g=3.0, \gamma=0.85$) to correct muddy/dark reflectance.
   - Upgraded spectral index visual evalscripts (`ndvi`, `ndwi`, `ndbi`) with continuous scientific color ramps (emerald green, ocean blue, amber-orange) rather than flat solid overlays.
   - Upgraded Sentinel-1 SAR radar visual composite with balanced dB scaling and multi-polarization difference blending ($VV$, $VH$, $VV-VH$).
   - Upgraded default rendering resolution to 512×512 with support for 1024×1024 downloads.

2. **Interactive Analytics Charts (Recharts)**:
   - **Land-Cover & GeoTIFF**: Class distribution Donut chart, surface area Bar chart (hectares and $\text{km}^2$), and metric badges.
   - **Bi-Temporal Change**: Side-by-side comparative Bar chart (Before vs. After mean index and Gain vs. Loss area) plus multi-year OSM infrastructure growth Line chart.
   - **Spectral Indices**: Pixel value distribution histogram curve and KPI summary cards (Mean, Median, P10, P90, Target Coverage %).
   - **Sentinel-1 SAR Radar**: Polarimetric backscatter intensity bar chart (VV, VH, Difference dB) and surface scatter partition chart.

3. **AI Planner Flexibility**:
   - Broadened capability detection and prompt guidance to accommodate diverse conversational queries (e.g., "How green is this area right now?", "Compare water between 2020 and 2024", "Is this area heavily urbanized?").

4. **Regression & Verification**:
   - All 209 backend unit tests pass.
   - Production frontend build (`npm run build`) complete.
   - Oxlint/ESLint: 0 warnings, 0 errors.
   - TypeScript (`tsc --noEmit`): 0 errors.
   - Live smoke checks: 13/13 passed (`qa-output/smoke-upgrade-check.json`).


