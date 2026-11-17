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
