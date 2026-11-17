# Current checkout verification — 6 November 2026

This report records a fresh verification pass after the history-race repair and LandCoverNet development experiment. It supersedes the “not rerun” verification gaps in the earlier continuation report for the checks listed here. It does not declare every requirement complete: the satellite model failed scientific acceptance, live ohsome v2 cannot be authenticated without the privately configured key, and public detail-map service failures persist outside installed regional coverage.

## Changes in this pass

- Corrected `scripts/browser_qa.py` cancellation recovery coverage. WebKit could complete the fixture planner and navigate to `/analysis` before the delayed cancel click; the test incorrectly assumed it must still be on `/query`. It now verifies the enabled retry action on whichever of those two valid routes is active. This was a harness assumption, not an application cancellation defect. The test still verifies that cancellation is surfaced and a subsequent analysis completes.
- No production model, dataset, credential, port, or runtime configuration was changed. Earlier applied source changes and their checks are documented in `../renewed-20261106T055211Z/REPORT.md`.

## Module outcomes

| Area | Current evidence and outcome |
|---|---|
| Earth, location and navigation | Passed all 3 browser engines. Direct routes, history back/forward, legacy `/explore` handling, all eight exposed pages, and eight desktop/tablet/mobile/landscape viewport sizes are covered in the browser suite. A separate fresh mobile session passed partial-location-data retry, duplicate-name disambiguation, reduced-motion touch rotation, and no country selection during globe drag. |
| Consent, real tiles and local map | Passed. Fresh globe and rejected consent sent no tile/detail requests. After consent, real OSM tiles loaded; 250 dated Geofabrik features were returned in the actual Ahmedabad coverage; the real hospital popup linked to its OSM feature; panning fetched a new viewport without changing the analysis AOI. |
| Public detail maps outside regional coverage | Failure/recovery behavior passed; global provider service did not. A real London request returned “Could not load infrastructure. The public provider may be busy.” with no stale Ahmedabad features. The explicit retry remained responsive during provider cooldown, and moving back to Ahmedabad restored the local snapshot. No successful live London detail response is claimed. Public Overpass capacity remains an external blocker. |
| Local planner and optical | Passed real flow. Installed Ollama `llama3.2:3b` and CDSE credentials were verified. Planner-driven optical analysis completed, with four true-colour/index renders and provenance; a separate direct optical action was covered in the UI regression suite. |
| Historical satellite change | Passed real satellite flow and report export. The report contains the requested 2019 and 2025 periods, before/after imagery, measurements, source provenance and run metadata. Optional mapping history failed honestly with `Infrastructure history provider failed for shop_count`; the satellite change result remained usable. The delayed-history race recovery browser regression also passed with clean later-run report state. |
| SAR radar | Passed real Sentinel-1 analysis, render, and JSON report export. |
| Land-cover inference | Real inference and report flow passed; the output remains explicitly experimental. The separate frozen LandCoverNet development comparison failed acceptance: best accuracy 63.30%, mean IoU 44.40%, balanced accuracy 78.56%, macro F1 55.76%, artificial-surface IoU 1.29%. The final test stayed closed; production model SHA is unchanged. Scientific reliability is **not** passed. |
| GeoTIFF upload | Passed actual local GeoTIFF inference and report download; report retained upload hash and upload source semantics. |
| Reports/evidence | Five real JSON reports were downloaded and parsed: planner-driven optical, direct change, SAR, segmentation and upload. The browser journey checked timestamps, run metadata, report mode, imagery/source hashes and the upload’s absence of satellite provenance. A new session showed the documented empty in-memory report state. |
| ohsome v2 | Unit/regression behavior passed in the backend suite, but live v2 authentication/integration remains unverified. A fresh settings check confirmed `OHSOME_API_KEY` is absent without printing secret values. The current live change report’s optional-history error came from v1 fallback. Configure a free key privately in `backend/.env` for one bounded live v2 verification; never paste it into chat or include it in evidence. |

## Fresh test and build results

- `cd backend && .venv/bin/python -m pytest -q` — **206 passed, 29 warnings**. Output: [`pytest.txt`](pytest.txt). Warnings include upstream Starlette/httpx deprecation and Rasterio fixture georeferencing/nodata warnings; they were retained.
- `.venv/bin/python test_local_port.py` — passed; `.venv/bin/python -m pip check` — no broken requirements. Outputs: [`local-port.txt`](local-port.txt), [`pip-check.txt`](pip-check.txt).
- `node scripts/test_geography.mjs` and `node scripts/test_earth_texture.mjs` — passed. Outputs: [`geography.txt`](geography.txt), [`earth-texture.txt`](earth-texture.txt).
- `npm run lint` — passed; `./node_modules/.bin/tsc --noEmit` — passed. Outputs: [`lint.txt`](lint.txt), [`typescript.txt`](typescript.txt).
- `npm run build` — passed, all eight application routes emitted. Output: [`build.txt`](build.txt). Existing vinext dynamic-import, sourcemap, and route-classification warnings remain visible.
- Fresh dependency advisories: `npm audit --json` found **0 advisories across 455 dependencies** ([`npm-audit-approved.json`](npm-audit-approved.json)); `scripts/dependency_osv.py` found **0 vulnerable packages among 50 installed Python packages** ([`python-osv-approved.json`](python-osv-approved.json)). Initial sandbox DNS failures are retained as `*-sandbox-failure` artifacts; the bounded public queries succeeded with approved network access. Neither check uploads source or environment values.
- `git diff --check` — passed after the harness repair.
- Browser regression: Chromium, Firefox and WebKit each passed all eight routes at all eight viewports. Results/screenshots/downloads: [`browser-qa.json`](../../../qa-output/verification-20261106T100000Z/browser-harness-retest/browser-qa.json). Earlier failed WebKit output from before the harness correction is preserved separately at `../../../qa-output/verification-20261106T100000Z/browser-approved/`.
- Fresh discovery: four mobile/touch, location recovery, local docs and external-request checks passed. [`discovery.json`](../../../qa-output/verification-20261106T100000Z/discovery/discovery.json).
- Delayed-history browser fixture: passed, pending history and image requests cancelled, no browser errors. [`result.json`](../../../qa-output/verification-20261106T100000Z/history-race/result.json). This is a UI fixture, not a real ohsome response.

## Live service and integration evidence

The frontend was already listening on port 3000 from the SatQuery project’s `vinext dev --port 3000` process (PID 28081). Port 8004 was free; this pass started the API using `backend/.venv/bin/python run.py` (supervisor PID 50259, worker PID 50268). Ollama remained on port 11434 (existing PID 892, not stopped). All API/frontend health checks, STAC GET, Ollama model presence, CDSE client-credentials authentication and model checksum passed. [`readiness.json`](readiness.json) distinguishes health from actual authentication/readiness.

- Live API smoke: **13 checks passed** across local planner, optical analysis and four renders, historical change, SAR, experimental segmentation and local GeoTIFF upload. [`live-smoke-approved.json`](live-smoke-approved.json).
- Real-browser workflow timings in this run: optical 20.348 s, change 6.584 s, SAR 4.501 s, land-cover inference 5.598 s, upload 0.333 s. These are observed local end-to-end runs, not stable provider benchmarks. Five JSON report hashes: `current d0e3f7d5…f294da`, `change 8e83f1e8…50075`, `sar 046e3703…36145`, `landcover 8989420c…376c3a`, `uploads 160f9666…548f1`. The actual files and images are in `../../../qa-output/verification-20261106T100000Z/live-browser/`.
- Live mapping journey: eight checks passed, zero browser errors and response-body errors. It verified consent, real tiles, source-linked popup, AOI preservation, viewport refresh, honest outside-coverage error, retry and recovery. [`journeys.json`](../../../qa-output/verification-20261106T100000Z/live-maps/journeys.json), screenshots and each feature response are alongside it.

The live application remains local-only on the fixed ports; no server was exposed publicly. The API and frontend were left running so the user can continue using the verified checkout.

## Scientific and external blockers

- **Segmentation scientific status:** no qualified satellite segmentation model. The candidate failed the frozen development gates; keep `backend/models/landcover.onnx` unchanged (SHA-256 `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`). Detailed protocol, per-class metrics, confusion matrices, asset hashes and candidate hashes are in `../renewed-20261106T055211Z/tree-development/`. No final test was opened.
- **Mapping history:** v2 live verification requires a free `OHSOME_API_KEY` configured privately. Current v1 fallback’s per-metric timeout/error remains visible as an optional-history limitation. Satellite change remains usable.
- **Street details:** current outside-coverage provider failure was reproduced honestly; the dated local snapshot covers only its documented Western India region. There is no reliable global live detail result.
- **Not certified here:** sustained-load/leak tests, clean-machine installation, and every boundary variant beyond the recorded suites. This pass does not claim those as passed.

## Source/artifact integrity and run commands

The production ONNX SHA-256 is `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`. Main changed-source hashes at this pass: `components/satquery-provider.tsx` `1109b785f200df2c16bfd7996e80c05b09fb060713573b1728af6ce9854b502d`; `scripts/browser_qa.py` `f5b217420bb0dd9665a27bc572d78668707f7e6924852b1ab9c25589bb0977af`; `backend/app/infrastructure.py` `e28648ba69739aa471ca4133ea84d4e4a955ab1364c9aa5373dd2e30989a50d8`.

If services are stopped, start the frontend from the project root with `npm run dev` (port 3000), the API from `backend/` with `.venv/bin/python run.py` (port 8004), and local Ollama on port 11434 if planning is desired. Do not select alternate ports if occupied. Existing service ownership and fixed-port behavior were respected during this check.

## Resume

Read this report, then `../renewed-20261106T055211Z/REPORT.md` and `../audit-20261105/RESUME.md`. The application’s local analysis and failure/recovery flows listed above passed current verification. Continue with the remaining external key/provider gaps and scientific model evidence; do not claim global Overpass availability or a qualified segmentation model. Preserve all dated evidence and the dirty worktree.
